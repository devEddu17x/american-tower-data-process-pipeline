"""
SageMaker Serverless CPU Inference Service for Spark MLlib PipelineModels.

Implements SageMaker's /ping and /invocations HTTP endpoints on port 8080.
Automatically resolves both flat (models/<model>/) and run_id-versioned
(models/<model>/run_id=<latest>/productivo/) Spark MLlib PipelineModels from S3,
runs real PySpark MLlib .transform() in local[1] mode, and optionally persists
predictions to s3://<GOLD_BUCKET>/predicciones_modelos/ for QuickSight DIRECT_QUERY.
"""

import io
import math
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

import boto3
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from flask import Flask, jsonify, request
from pyspark.ml import PipelineModel
from pyspark.sql import SparkSession, functions as F

app = Flask(__name__)

REGION = os.environ.get("AWS_DEFAULT_REGION", "us-east-1")
ARTIFACTS_BUCKET = os.environ.get("ARTIFACTS_BUCKET", "")
GOLD_BUCKET = os.environ.get("GOLD_BUCKET", "")
PREDICCIONES_PREFIX = os.environ.get("PREDICCIONES_PREFIX", "predicciones_modelos/")
LOCAL_MODEL_ROOT = Path("/tmp/models")

s3 = boto3.client("s3", region_name=REGION)
MODEL_CACHE: dict[str, PipelineModel] = {}
MODEL_PREFIX_CACHE: dict[str, str] = {}
_SPARK = None

STRING_COLS = {"ubigeo", "departamento", "provincia", "distrito"}
INT_COLS = {"year_objetivo", "quarter_objetivo", "quarter"}

PREDICTION_SCHEMA = pa.schema([
    ("inference_id", pa.string()),
    ("inference_timestamp", pa.timestamp("us")),
    ("modelo", pa.string()),
    ("autor", pa.string()),
    ("ubigeo", pa.string()),
    ("year_objetivo", pa.int32()),
    ("quarter_objetivo", pa.int32()),
    ("vel_origen_mbps", pa.float64()),
    ("pred_descarga_mbps", pa.float64()),
    ("indice_prioridad", pa.float64()),
])


def get_spark() -> SparkSession:
    global _SPARK
    if _SPARK is None:
        os.makedirs("/tmp/spark", exist_ok=True)
        _SPARK = (
            SparkSession.builder.master("local[1]")
            .appName("american-tower-sagemaker-mllib")
            .config("spark.driver.host", "127.0.0.1")
            .config("spark.driver.bindAddress", "127.0.0.1")
            .config("spark.local.dir", "/tmp/spark")
            .config("spark.driver.memory", "2048m")
            .config("spark.sql.shuffle.partitions", "2")
            .config("spark.ui.enabled", "false")
            .getOrCreate()
        )
        _SPARK.sparkContext.setLogLevel("ERROR")
    return _SPARK


def prefix_has_metadata(bucket: str, prefix: str) -> bool:
    resp = s3.list_objects_v2(
        Bucket=bucket, Prefix=f"{prefix.rstrip('/')}/metadata/", MaxKeys=1
    )
    return resp.get("KeyCount", 0) > 0


def resolve_model_s3_prefix(bucket: str, model_name: str) -> str:
    """Resolve either flat models/<name>/ or latest models/<name>/run_id=<id>/productivo/."""
    base = f"models/{model_name}/"
    if prefix_has_metadata(bucket, base):
        return base

    paginator = s3.get_paginator("list_objects_v2")
    run_ids: set[str] = set()
    pattern = re.compile(rf"^models/{re.escape(model_name)}/(run_id=[^/]+)/")
    for page in paginator.paginate(Bucket=bucket, Prefix=base, Delimiter="/"):
        for cp in page.get("CommonPrefixes", []):
            match = pattern.match(cp["Prefix"])
            if match:
                run_ids.add(match.group(1))

    for run_dir in sorted(run_ids, reverse=True):
        prod_prefix = f"{base}{run_dir}/productivo/"
        if prefix_has_metadata(bucket, prod_prefix):
            return prod_prefix

    raise FileNotFoundError(
        f"No Spark MLlib PipelineModel metadata found under s3://{bucket}/{base}"
    )


def download_s3_prefix(bucket: str, prefix: str, target_dir: Path) -> Path:
    paginator = s3.get_paginator("list_objects_v2")
    found = False
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            key = obj["Key"]
            if key.endswith("/"):
                continue
            rel = key[len(prefix):].lstrip("/")
            dest = target_dir / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            s3.download_file(bucket, key, str(dest))
            found = True
    if not found:
        raise FileNotFoundError(
            f"No Spark MLlib model artifacts found at s3://{bucket}/{prefix}"
        )
    return target_dir


def load_spark_model(model_name: str) -> PipelineModel:
    if model_name in MODEL_CACHE:
        return MODEL_CACHE[model_name]
    if not ARTIFACTS_BUCKET:
        raise RuntimeError("ARTIFACTS_BUCKET environment variable is not configured.")

    get_spark()
    resolved_prefix = resolve_model_s3_prefix(ARTIFACTS_BUCKET, model_name)
    safe_dir_name = resolved_prefix.strip("/").replace("/", "__")
    local_dir = LOCAL_MODEL_ROOT / safe_dir_name
    if not (local_dir / "metadata").exists():
        download_s3_prefix(ARTIFACTS_BUCKET, resolved_prefix, local_dir)

    model = PipelineModel.load(str(local_dir))
    MODEL_CACHE[model_name] = model
    MODEL_PREFIX_CACHE[model_name] = f"s3://{ARTIFACTS_BUCKET}/{resolved_prefix}"
    return model


def build_spark_dataframe(spark: SparkSession, records: list[dict]):
    normalized = []
    for rec in records:
        row = {}
        for k, v in rec.items():
            if k in STRING_COLS:
                row[k] = "" if v is None else str(v)
            elif k in INT_COLS:
                row[k] = None if v is None else int(v)
            elif isinstance(v, (int, float)):
                row[k] = float(v) if math.isfinite(float(v)) else None
            elif v is None:
                row[k] = None
            else:
                row[k] = str(v)
        # Ensure alias parity across all 4 models if caller omitted one
        if "vel_t" not in row and "vel_origen_mbps" in row:
            row["vel_t"] = float(row["vel_origen_mbps"])
        if "log_media_4t" not in row and "log_vel_media_4t" in row:
            row["log_media_4t"] = row["log_vel_media_4t"]
        if "variacion_log_t" not in row and "log_vel_delta_1t" in row:
            row["variacion_log_t"] = row["log_vel_delta_1t"]
        normalized.append(row)

    sdf = spark.createDataFrame(pd.DataFrame(normalized))
    for col_name in sdf.columns:
        if col_name in STRING_COLS:
            sdf = sdf.withColumn(col_name, F.col(col_name).cast("string"))
        elif col_name in INT_COLS:
            sdf = sdf.withColumn(col_name, F.col(col_name).cast("int"))
        else:
            sdf = sdf.withColumn(col_name, F.col(col_name).cast("double"))
    return sdf


def compute_priority_index(rec: dict, pred_val: float) -> float | None:
    if "indice_prioridad" in rec and rec["indice_prioridad"] is not None:
        return float(rec["indice_prioridad"])

    tests = float(rec.get("tests", math.expm1(float(rec.get("log_tests_t", 0.0)))))
    teselas = float(rec.get("teselas_observadas_t", rec.get("teselas_observadas", 0.0)))
    if tests < 10 or teselas < 2:
        return None

    log_pop = float(rec.get("log_poblacion_2020", 9.5))
    cov_4g = float(rec.get("pct_cobertura_4g_imputada", 50.0))
    score_vel = max(0.0, min(1.0, 1.0 - (pred_val - 12.0) / 55.0))
    score_pop = max(0.0, min(1.0, (log_pop - 6.0) / 6.5))
    score_cov = max(0.0, min(1.0, 1.0 - max(0.0, min(100.0, cov_4g)) / 100.0))
    return round(100.0 * (0.40 * score_vel + 0.35 * score_pop + 0.25 * score_cov), 2)


def persist_predictions_to_gold(rows: list, inference_id: str) -> str:
    df = pd.DataFrame(rows)
    table = pa.Table.from_pandas(df, schema=PREDICTION_SCHEMA, preserve_index=False)
    buf = io.BytesIO()
    pq.write_table(table, buf, compression="snappy")
    buf.seek(0)
    key = f"{PREDICCIONES_PREFIX.rstrip('/')}/inference_{inference_id}.parquet"
    s3.put_object(Bucket=GOLD_BUCKET, Key=key, Body=buf.getvalue())
    return f"s3://{GOLD_BUCKET}/{key}"


@app.route("/ping", methods=["GET"])
def ping():
    return jsonify({
        "status": "ok",
        "engine": "spark-mllib",
        "loaded_models": list(MODEL_CACHE.keys()),
        "resolved_prefixes": MODEL_PREFIX_CACHE,
    }), 200


@app.route("/invocations", methods=["POST"])
def invocations():
    payload = request.get_json(force=True, silent=True) or {}
    models = payload.get("models") or [payload.get("modelo", "gbt_regressor")]
    records = payload.get("records", [])
    persist = bool(payload.get("persist_to_gold", False))

    if not records:
        return jsonify({"error": "Provide a non-empty 'records' list."}), 400

    spark = get_spark()
    inference_id = uuid.uuid4().hex[:12]
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    sdf = build_spark_dataframe(spark, records)
    results = []
    errors = []

    for model_spec in models:
        if isinstance(model_spec, dict):
            model_name = model_spec["modelo"]
            autor = model_spec.get("autor", "equipo")
        else:
            model_name = str(model_spec)
            autor = payload.get("autor", "equipo")

        try:
            model = load_spark_model(model_name)
            transformed = model.transform(sdf)
            pred_col = "prediction" if "prediction" in transformed.columns else "pred_gamma"
            scored = transformed.select(pred_col).toPandas()[pred_col].tolist()
        except Exception as exc:
            errors.append({"modelo": model_name, "error": f"{type(exc).__name__}: {exc}"})
            continue

        for rec, pred in zip(records, scored):
            vel_origen = float(
                rec.get("vel_origen_mbps", rec.get("vel_t", rec.get("vel_descarga_mbps", 0.0)))
            )
            pred_val = max(0.0, float(pred))
            results.append({
                "inference_id": inference_id,
                "inference_timestamp": now,
                "modelo": model_name,
                "autor": autor,
                "ubigeo": str(rec.get("ubigeo", "")).zfill(6),
                "year_objetivo": int(rec.get("year_objetivo", 2026)),
                "quarter_objetivo": int(rec.get("quarter_objetivo", 2)),
                "vel_origen_mbps": vel_origen,
                "pred_descarga_mbps": round(pred_val, 4),
                "indice_prioridad": compute_priority_index(rec, pred_val),
            })

    if not results and errors:
        return jsonify({"inference_id": inference_id, "error": "Inference failed", "details": errors}), 500

    gold_uri = None
    if persist and GOLD_BUCKET and results:
        gold_uri = persist_predictions_to_gold(results, inference_id)

    for r in results:
        r["inference_timestamp"] = r["inference_timestamp"].isoformat() + "Z"

    return jsonify({
        "inference_id": inference_id,
        "count": len(results),
        "gold_uri": gold_uri,
        "predictions": results,
        "errors": errors,
    }), 200
