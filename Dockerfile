FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*
WORKDIR /app
RUN git clone --depth 1 https://github.com/HellFrog655/safe-send . && pip install --no-cache-dir -r requirements.txt
ENV HOST=0.0.0.0 PORT=7860 SCALE=0.001 START_BLOCK=12228860 \
    SEEDS=0x9728f9D5f109B7fEb96Ee9843607263ec9a0bd98,0x699ed266FfaFa51e69039def2116a4011DA4471a \
    REPORTED=0x1E8D9c86C2fD51FFd61F7adcF87BdBb32bDE3897 \
    EXPLORER=https://sepolia.etherscan.io
EXPOSE 7860
CMD ["gunicorn", "-w", "1", "--threads", "8", "--timeout", "120", "-b", "0.0.0.0:7860", "risk_api:app"]
