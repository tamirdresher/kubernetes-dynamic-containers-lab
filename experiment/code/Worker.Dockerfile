FROM docker.io/library/python@sha256:25ec71a3df55517ab5f6f2fcd0e45b8dba3d197faf0ef2e5611a9a8bbd495c1e
LABEL experiment.owner="dynamic-containers-lab"
COPY worker.py /opt/worker.py
USER 1000:1000
ENTRYPOINT ["python", "-u", "/opt/worker.py"]
