FROM python:3.8-slim@sha256:1d52838af602b4b5a831beb13a0e4d073280665ea7be7f69ce2382f29c5a613f

WORKDIR /opt/fictitious-play
COPY requirements.lock ./requirements.lock
RUN python -m pip install --no-cache-dir pip==22.0.4 setuptools==65.5.0 wheel==0.44.0 \
    && python -m pip install --no-cache-dir -r requirements.lock

ENV PYTHONHASHSEED=0
