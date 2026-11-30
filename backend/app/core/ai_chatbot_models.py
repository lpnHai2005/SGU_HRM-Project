"""Provider selection for chat, policy retrieval, and evaluation."""

from app.core.config import settings

POLICY_VECTOR_DIMENSIONS = 1024


def policy_embedding_model() -> str:
    # Existing Gemini vectors store the bare model name.
    return settings.EMBEDDING_MODEL.removeprefix("gemini/")


def get_llm(temperature: float | None = None, *, json_mode: bool = False):
    provider, model = settings.LLM_MODEL.split("/", 1)
    temperature = settings.LLM_TEMPERATURE if temperature is None else temperature
    if provider == "gemini":
        if not settings.GEMINI_API_KEY:
            return None
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(
            model=model,
            google_api_key=settings.GEMINI_API_KEY,
            vertexai=False,
            temperature=temperature,
            response_mime_type="application/json" if json_mode else None,
        )

    if provider == "cohere":
        if not settings.COHERE_API_KEY:
            return None
        from langchain_cohere import ChatCohere

        if json_mode:
            # Ragas calls generate_prompt directly, so Runnable.bind cannot supply JSON mode.
            class CohereJsonChat(ChatCohere):
                @property
                def _default_params(self):
                    return {**super()._default_params, "response_format": {"type": "json_object"}}

            return CohereJsonChat(model=model, cohere_api_key=settings.COHERE_API_KEY, temperature=temperature)
        return ChatCohere(model=model, cohere_api_key=settings.COHERE_API_KEY, temperature=temperature)

    if not settings.MISTRAL_API_KEY:
        return None
    from langchain_mistralai import ChatMistralAI

    return ChatMistralAI(
        model=model,
        api_key=settings.MISTRAL_API_KEY,
        temperature=temperature,
        model_kwargs={"response_format": {"type": "json_object"}} if json_mode else {},
    )


def get_embeddings():
    provider, model = settings.EMBEDDING_MODEL.split("/", 1)
    if provider == "gemini":
        if not settings.GEMINI_API_KEY:
            return None
        from langchain_google_genai import GoogleGenerativeAIEmbeddings

        return GoogleGenerativeAIEmbeddings(
            model=f"models/{model}",
            google_api_key=settings.GEMINI_API_KEY,
            output_dimensionality=POLICY_VECTOR_DIMENSIONS,
            vertexai=False,
        )

    if provider == "cohere":
        if not settings.COHERE_API_KEY:
            return None
        from langchain_cohere import CohereEmbeddings

        return CohereEmbeddings(model=model, cohere_api_key=settings.COHERE_API_KEY)

    if not settings.MISTRAL_API_KEY:
        return None
    from langchain_mistralai import MistralAIEmbeddings

    return MistralAIEmbeddings(model=model, api_key=settings.MISTRAL_API_KEY)
