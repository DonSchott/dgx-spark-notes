FROM python:3.12-slim
RUN pip install --no-cache-dir fastmcp==4.2.6 youtube-transcript-api==1.2.5 numpy==2.5.5 \
 && python -c "import fastmcp, youtube_transcript_api, numpy, requests"
WORKDIR /app
COPY server.py .
ENV PYTHONUNBUFFERED=1
CMD ["python", "server.py"]
