# Big Data & Analytics Infrastructure - Agent Context & Guidelines

## 1. Project Context & Objective

This repository provisions a reproducible, production-grade cloud environment for the **Big Data and Data Analytics** university curriculum (Hadoop, HDFS, Spark, MLlib, and Structured Streaming) on AWS using Infrastructure as Code (IaC) with Terraform.

The architectural pattern avoids legacy manual VM configurations, prioritizing a cloud-native **AWS EMR on EC2** deployment controlled remotely via **VS Code Remote-SSH**, leveraging S3 for storage decoupling, and enforcing strict cost governance through auto-termination policies.

---

## 2. Core Architectural Principles & Guardrails

- **Strict Cost Governance:**
- Never provision NAT Gateways. Outbound internet traffic uses an Internet Gateway in a public subnet; intra-AWS S3 traffic routes through a free S3 Gateway VPC Endpoint.
- Idle timeout auto-termination must be set on the EMR cluster (`idle_timeout = 3600` seconds).
- Default development topology is minimal: 1 Master node (m5.xlarge), 0 to 1 Core nodes. Core nodes should evaluate Spot instances where feasible.

- **Network & Security Boundaries:**
- Master Security Group accepts ingress SSH (port 22) **only** from `var.my_ip/32`.
- Slaves (Core/Task) Security Group accepts traffic exclusively from the Master SG and internally from itself. No direct internet ingress.
- Service Access SG governs internal AWS EMR control plane communication over port 9443.

- **Storage & Compute Decoupling:**
- Compute is ephemeral. The HDFS on EBS storage terminates with the cluster.
- Persistent scripts, artifacts, datasets, and bootstrap files reside in Amazon S3.
- `enable_emr` toggle preserves all S3 Data Lake buckets while destroying EC2 compute resources to eliminate idle costs.

- **Production Scaled Topology (11 Nodes / 44 vCPUs / 176 GB RAM):**
- 1 Master node (`m5.xlarge`, On-Demand): 4 vCPUs, 16 GB RAM (YARN coordinator, PySpark driver, Jupyter kernel).
- 2 Core nodes (`m5.xlarge`, On-Demand): 8 vCPUs, 32 GB RAM (HDFS distributed storage & execution).
- 8 Task nodes (`m5.xlarge`, Spot): 32 vCPUs, 128 GB RAM (pure Spark worker execution, bid price $0.192 USD/hr).
- Quota compliance: Exactly 12 / 16 Standard On-Demand vCPUs and 32 / 32 Standard Spot vCPUs. Zero quota violations.
- Service-linked role `AWSServiceRoleForEC2Spot` active in AWS account.

- **Ultra-Fast Bootstrap via S3 Virtualenv Cache:**
- Full analytical geospatial stack (`apache-sedona==1.7.2`, `geopandas==1.0.1`, `rasterio==1.3.11`, `shapely==2.0.6`, `pyproj==3.6.1`, `pyogrio==0.10.0`, `pyarrow==17.0.0`, `openpyxl==3.1.5`, `boto3==1.42.97`) is pre-compiled and cached in `s3://${artifacts_bucket}/envs/american-tower-venv.tar.gz` (174 MB).
- Nodes download and decompress the environment in ~3 seconds, bypassing pip compilation.
- System tool `bsdtar` is installed via `sudo dnf install -y bsdtar` during bootstrap.
- Jupyter kernel `American Tower - PySpark` is automatically registered for user `hadoop`.

### Data Lake Dedicated Buckets & Layout

| Bucket / Ruta | Contenido |
| --- | --- |
| `bronze` (`<fuente>/`, `incoming/ookla/`) | Archivos originales organizados por dominio (`ookla/`, `inei/`, `osiptel_cobertura/`, `osiptel_estaciones/`, `worldpop/`) y prefijo incremental para Lambda. |
| `silver` (`<tabla>/`) | Tablas normalizadas en Parquet Snappy (`ookla_teselas/period_id=.../`, `distritos/`, `trimestres/`, `osiptel_cobertura/`, `worldpop_2020/`). |
| `gold` (`<tabla>/`) | Tablas integradas y aprobadas para Glue/Athena/QuickSight (`panel_distrital/year=.../`, `contexto_territorial/`, `predicciones_modelos/`). |
| `operations` (`manifests/{bronze,silver,gold}_latest.json`) | Punteros estables al último manifiesto exitoso de cada capa. |
| `operations` (`run_id=<id>/`) | Auditoría inmutable por corrida: manifiestos `_SUCCESS.json`, cuarentenas (`silver/cuarentena/`), eventos Spark (`eventos_spark/`), benchmarks (`rendimiento/`) y métricas/figuras de modelos. |
| `operations` (`athena-results/`, `incremental/ookla/<YYYYQ#>/`, `cache/`) | Resultados de Athena, recibos/cuarentenas incrementales y caché temporal. |
| `artifacts` (`envs/`, `scripts/`, `logs/`, `models/<modelo>/`) | Entorno virtual precompilado, scripts EMR, logs del clúster y `PipelineModel` de evaluación/producción por modelo. |

---

## 3. Repository Topology

```text
.
├── notebooks/
│   ├── 01_ingesta_bronze.ipynb
│   ├── 02_silver_limpieza_y_calidad.ipynb
│   ├── 03_gold_integracion_distrital.ipynb
│   ├── 04_optimizacion_y_escalabilidad.ipynb
│   ├── 05_analisis_exploratorio_y_modelo_base.ipynb
│   ├── 06_modelo_gbt_regressor.ipynb
│   └── 07_Huber_L2_Interacciones.ipynb
├── scripts/
│   ├── connect_emr.sh                    # Automated SSH, SSM key fetch, tunnels & VS Code Remote (operator)
│   └── rollback_quarter.sh               # Rollback incremental quarter demo script (operator)
└── terraform/
    ├── bootstrap/                        # Remote state backend (S3 bucket with native locking)
    ├── envs/
    │   └── dev/                          # Root dev environment orchestration
    ├── services/
    │   ├── emr/                          # EMR bootstrap.sh & incremental PySpark jobs
    │   ├── lambda/                       # Python Lambda handlers (bronze-to-emr-trigger)
    │   └── sagemaker/inference/          # Spark MLlib CPU Serverless Inference container
    └── modules/
        ├── networking/                   # VPC, Subnet, IGW, S3 Gateway Endpoint, EMR Security Groups
        ├── iam/                          # EMR Service Role, EC2 Role (S3 + QuickSight refresh), Instance Profile
        ├── integrations/iam_to_emr/      # IAM propagation safety sleep module
        ├── s3/                           # Data Lake 5-bucket architecture with force_destroy = false
        ├── emr/                          # EMR Cluster (Master + Core) & Spot Task Instance Group
        ├── catalog/                      # Glue Data Catalog, Athena v3 Workgroup, QuickSight Data Source & Datasets
        ├── lambda/                       # S3 incoming/ookla/ -> Lambda -> EMR Step trigger
        └── sagemaker/                    # ECR repository, IAM Execution Role, Serverless CPU Endpoint (toggle)
```

---

## 4. Cluster Architecture & Operational Interfaces

### Web Monitoring & Tunneling Strategy
Because AWS EMR enforces the strict account-level *Block Public Access* policy, web consoles cannot expose unauthenticated ports to the public internet (`0.0.0.0/0`). Connectivity is resolved via secure SSH port forwarding:

| Interface | Remote Port | Local URL | Description |
| :--- | :---: | :--- | :--- |
| **Spark History Server** | `18080` | `http://localhost:18080` | Official Spark Web UI with persistent event logs, Bootstrap styling, DAG visualization, and real-time Incomplete Applications view. |
| **YARN ResourceManager** | `8088` | `http://localhost:8088` | Cluster overview, live metrics, memory/vCPU allocation, and status of all 10 worker nodes. |
| **Spark Driver UI** | `4040` | `http://localhost:4040` | Dynamic ephemeral port active only while a SparkSession is running (wrapped in YARN AmIpFilter). |

*Note on LocalForward routing:* In Amazon EMR, YARN binds to the private VPC IP rather than loopback `127.0.0.1`. The SSH tunnels in `connect_emr.sh` and Terraform's `.ssh/config` forward directly to `${MASTER_DNS}` (which resolves internally to the private IP), preventing connection rejections.

---

## Modelado distrital y publicación de inferencias

Los notebooks 06 y 07 consumen el panel distrital y el contexto Gold de forma independiente. El notebook 07, de Alba Malca, implementa regresión Huber con regularización L2 e interacciones mediante Spark MLlib. Estima el cambio de velocidad en Mbps y reconstruye la velocidad futura. El preprocesamiento aprendido forma parte del PipelineModel; la construcción de rezagos e indicadores requiere las características temporales preparadas por la libreta. OSIPTEL 2023 se utiliza únicamente en el índice territorial actual.

Los artefactos Huber separan evaluación y producción en `s3://<artifacts>/models/huber_l2_interacciones/run_id=<corrida>/`. El producto trimestral se publica en `s3://<gold>/predicciones_modelos/modelo_huber_l2_interacciones.parquet`, con el contrato compartido de inferencias, autora `Alba Malca` e índice nullable. El mapa conserva el universo distrital y diferencia los distritos sin índice mediante color gris.

La ruta de consumo es S3 Gold → tabla Glue `predicciones_modelos` → Athena → dataset QuickSight `Inferencias de Modelos (dev)`, configurado como DIRECT_QUERY. La celda final del notebook 07 sigue el patrón de publicación del 06 y solo utiliza la API de S3. Puede verificar una publicación existente sin Spark ni reentrenamiento; no inicia ingestas SPICE ni modifica el dashboard. El dataset SPICE `Panel Distrital Enriquecido` mantiene una función distinta sobre el panel histórico.

La corrida y las métricas ejecutadas del notebook 07 se documentan en [README.md](README.md) y [AGENTS.md](AGENTS.md). La integración con el servicio SageMaker no queda resuelta únicamente por guardar un PipelineModel. El servicio actual busca `models/<modelo>/`, mientras que Huber guarda versiones por corrida; permanece pendiente resolver esa selección y verificar las características de entrada requeridas para inferencia.

---

## 5. Agent Operational Standards

- **Lifecycle Safety:** Never modify `core_instance_group` or `configurations_json` without checking `lifecycle { ignore_changes = [os_release_label, configurations_json] }` to avoid unwanted cluster destruction.
- **Quota Awareness:** Keep On-Demand vCPUs under 16 and Spot vCPUs under 32 in `us-east-1`.
- **Terraform Formatting & Validation:** Always validate HCL with `terraform fmt` and `terraform validate`.
- **No Hardcoded Credentials:** Never hardcode ARNs, IPs, or key pairs; use input variables, SSM Parameter Store, or dynamic instance metadata.
