# Chandra OCR 2 on llama.cpp, for the ocrserver wrapper: one page at a time over
# HTTP. The model is not in the image: the first start fetches the one that fits
# the GPU into /models (see entrypoint.sh).
FROM ghcr.io/ggml-org/llama.cpp@sha256:975f38f9d9eebbd53c0c0eeb76f9c1589683ac2bc659173836c79fcd0c5b0f10
COPY models.txt entrypoint.sh /opt/chandra/
ENV MODELS=/models NVIDIA_DRIVER_CAPABILITIES=compute,utility
VOLUME /models
EXPOSE 8080
ENTRYPOINT ["/opt/chandra/entrypoint.sh"]
LABEL org.opencontainers.image.version="0.2.0" \
      org.opencontainers.image.title="chandra-ocr-worker" \
      org.opencontainers.image.description="Chandra OCR 2 (GGUF) on llama.cpp; fetches the model that fits the GPU on first start. The model weights are under Datalab's modified OpenRAIL-M license (research/personal use, or organisations under USD 2M revenue and funding; no use competing with Datalab): https://github.com/datalab-to/chandra/blob/master/MODEL_LICENSE" \
      org.opencontainers.image.source="https://github.com/jikhanjung/ocrserver/tree/main/worker" \
      org.opencontainers.image.licenses="MIT"
