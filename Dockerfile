FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    git curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Install uv for fast, correct openhands CLI installation
RUN pip install --no-cache-dir uv

# Install openhands CLI via uv (same method as host)
RUN uv tool install openhands
ENV PATH="/root/.local/bin:$PATH"

WORKDIR /bench

# Benchmark Python deps (rarely change)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Benchmark code (changes often)
COPY agents/ agents/
COPY domains/ domains/
COPY mcp_harness/ mcp_harness/
COPY sandbox/ sandbox/
COPY core/ core/
COPY generators/ generators/
COPY *.py ./
COPY specs/ specs/

RUN mkdir -p /bench/results /bench/persistence

CMD ["python", "scenario_runner.py"]
