FROM mcr.microsoft.com/playwright/python@sha256:1d5f6a9023d01cfbde83df74ac04bd7993bdde2ca3533ae78d1d06db8a2bc9f2
ENV PYTHONDONTWRITEBYTECODE=1 HOME=/tmp
COPY requirements.txt /build/requirements.txt
RUN python -m pip install --no-cache-dir --require-hashes --only-binary=:all: -r /build/requirements.txt \
    && install -d -m 0770 -o pwuser -g pwuser /run/jarvis-render
COPY --chmod=0444 render.py /opt/render.py
USER pwuser
ENTRYPOINT ["python", "-I", "/opt/render.py"]
