#!/bin/zsh

set -eu

if [ -z "${LLAMA_CPP_BINARY:-}" ]; then
  echo "LLAMA_CPP_BINARY is not set"
  exit 1
fi

if [ -z "${MASKING_MODEL_PATH:-}" ]; then
  echo "MASKING_MODEL_PATH is not set"
  exit 1
fi

if [ ! -x "${LLAMA_CPP_BINARY}" ]; then
  echo "llama-cli not executable: ${LLAMA_CPP_BINARY}"
  exit 1
fi

if [ ! -f "${MASKING_MODEL_PATH}" ]; then
  echo "GGUF model not found: ${MASKING_MODEL_PATH}"
  exit 1
fi

echo "llama-cli: ${LLAMA_CPP_BINARY}"
echo "model: ${MASKING_MODEL_PATH}"
"${LLAMA_CPP_BINARY}" --version
