FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd -m dedut && mkdir data && chown dedut data
COPY dedut.py fingerprints.py ./
USER dedut
CMD ["python", "-u", "dedut.py"]
