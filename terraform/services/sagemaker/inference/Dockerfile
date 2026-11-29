FROM python:3.11-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080 \
    JAVA_HOME=/usr/lib/jvm/java-17-openjdk-amd64 \
    PYSPARK_PYTHON=python3 \
    PYSPARK_DRIVER_PYTHON=python3

RUN apt-get update && \
    apt-get install -y --no-install-recommends openjdk-17-jre-headless procps && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /opt/program

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

RUN python3 -c 'from pathlib import Path; p = Path("/usr/local/lib/python3.11/site-packages/pyspark/bin/spark-class"); s = p.read_text(); s2 = s.replace("CMD=()\n", "TMP_SPARK_CMD=$(mktemp /tmp/spark-cmd.XXXXXX)\nbuild_command \"$@\" > \"$TMP_SPARK_CMD\"\nCMD=()\n", 1).replace("done < <(build_command \"$@\")", "done < \"$TMP_SPARK_CMD\"\nrm -f \"$TMP_SPARK_CMD\"", 1); assert "TMP_SPARK_CMD" in s2 and "<(build_command" not in s2, "patch failed"; p.write_text(s2)'

COPY serve.py .

EXPOSE 8080

ENTRYPOINT ["gunicorn", "--bind", "0.0.0.0:8080", "--workers", "1", "--timeout", "180", "serve:app"]
