Copy these variables into a `.env` file (do not commit `.env` to git).

# Required
GITHUB_TOKEN=ghp_XXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX

# Optional (Hugging Face)
HF_API_TOKEN=hf_XXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX

# Optional (OpenAI-style)
OPENAI_API_KEY=sk-XXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX

# Evaluator / LLM provider configuration
# EVAL_PROVIDER options: hf | openai | custom | local | groq
# EVAL_MODEL: model identifier (e.g., llama-3.1-8b-instant or gpt-3.5-turbo)
# EVAL_API_URL: custom endpoint to POST inference requests to (used when EVAL_PROVIDER=custom|groq|local)
# EVAL_API_KEY: API key for the custom endpoint

# Groq example
# EVAL_PROVIDER=groq
# EVAL_MODEL=llama-3.1-8b-instant
# EVAL_API_URL=https://api.groq.ai/v1/inference
# EVAL_API_KEY=your_groq_api_key_here

# Other
# EXTRACTOR_MODEL=hf:google/flan-t5-small
# MAX_PROJECTS=2
# EVAL_TIMEOUT=20
