# Coforge AI Studio for the Voice Playground

**Archived integration.** Phase 4.1 rejects Coforge activation at application startup. Keep `COFORGE_ENABLED=false`. The adapter and offline tests are retained. The historical procedure below records the earlier investigation.

Coforge documents Model Garden as a unified API with model cards and request examples. The public material did not establish the exact GPT-5.2 model ID, the tenant's inference endpoint and success schema, or streaming support. A controlled diagnostic reached the gateway and returned a monthly quota error. The signed-in card and API example are the source for the remaining contract details. [Coforge Model Garden](https://quasarmarket.coforge.com/aistudio/model-garden) · [Coforge Model Garden overview](https://www.coforge.com/hubfs/Annual-Report-2025.pdf#page=18)

## Before configuring live testing

1. Open **Model Garden** in your authorized Coforge account and select the **GPT-5.2** model card. Open its API or code example. Copy the **entire HTTPS POST endpoint** to `COFORGE_API_URL` and the exact, case-sensitive value of the request body's `model` field to `COFORGE_MODEL`. The dashboard address is for browsing the catalog.
2. Obtain the authorized API key for that endpoint and put it directly in `COFORGE_API_KEY` in the ignored repository-root `.voice.env` file. Docker loads this file for the backend. The native backend reads it when launched from `backend/`. Keep it out of chat, terminal transcripts, frontend variables, and Git.
3. Read the documented successful **JSON response example**. Set `COFORGE_RESPONSE_TEXT_POINTER` to the JSON Pointer for the assistant's generated text. For example, an OpenAI-style example with `choices[0].message.content` corresponds to `/choices/0/message/content`. Use this example only if it matches your tenant's contract. If the example has input and output token counts, set both corresponding usage pointers. The adapter reports usage as unavailable when the mapped counts are absent or invalid.
4. Keep `YA_VOICE_MODE=mock` while preparing settings. Start live mode only after you have approval to send synthetic test speech and text to the configured providers.

```ini
YA_VOICE_MODE=mock
LLM_PROVIDER=mock
COFORGE_ENABLED=false
COFORGE_API_URL=
COFORGE_API_KEY=
COFORGE_MODEL=
COFORGE_TIMEOUT_SECONDS=15
COFORGE_RESPONSE_TEXT_POINTER=
# COFORGE_INPUT_TOKENS_POINTER=
# COFORGE_OUTPUT_TOKENS_POINTER=
```

The adapter sends a JSON POST with `X-API-KEY` and explicitly requests JSON. It does not send a streaming flag. A response with `text/event-stream` fails with a setup notice. Streaming remains unverified. Audio still streams to the browser after the complete LLM action is available.

| Optional setting | When to use it |
| --- | --- |
| `COFORGE_MESSAGE_MODE=chat` | Set only if the card supports `system`, `user`, and `assistant` messages. The default `user_only` sends bounded history, response language, and instructions in a single user message. |
| `COFORGE_MAX_TOKENS=128` | Default voice-classifier limit. Set a positive value up to 1000 if needed and supported. The spending guard reserves against this limit on each attempt. |
| `COFORGE_TOKEN_LIMIT_FIELD=max_completion_tokens` | Set only if the model card uses this alternative. The default is `max_tokens`, as in the supplied request specification. |
| `COFORGE_TEMPERATURE=0.8`, `COFORGE_TOP_P=0.9` | Add each only if the GPT-5.2 API example supports it. Both are omitted by default and range-checked when set. |

## Authorized Voice Playground test

1. After approval to re-enable Coforge, set `COFORGE_ENABLED=true`, `LLM_PROVIDER=coforge`, and `YA_VOICE_MODE=live` in `.voice.env`. Configure `YA_VOICE_STT_KEY`, `YA_VOICE_TTS_KEY`, and the four positive speech and LLM rates documented in the [voice engine guide](VOICE_ENGINE.md). `YA_VOICE_LLM_KEY` is for the Sarvam LLM path and is unnecessary for Coforge.
2. Recreate the backend with `docker compose up -d --force-recreate backend`, or restart the native Uvicorn process using the [README](../README.md). Sign in as an administrator or operator and open [Voice Playground](http://127.0.0.1:5173/#voice). Its provider label shows **Conversation · Coforge**. Live microphone audio still goes to Sarvam for recognition and synthesis. Coforge receives the bounded text context used to select the dialogue action.
3. Choose Telugu, Hindi, English, or Auto Detect. Use an invented general enquiry, such as “I’m looking for a plot near Hyderabad.” Greeting, language-switch requests, and some verification requests are handled locally, so use a normal qualifying enquiry to exercise the model. Check that LLM time appears in **Server STT / LLM / TTS** and provider token counts appear when configured. The engine speaks the reviewed reply associated with the model's action, rather than arbitrary generated property claims.
4. Return `COFORGE_ENABLED` to `false` and `LLM_PROVIDER` and `YA_VOICE_MODE` to `mock`. Recreate or restart the backend when the test is complete. `LLM_PROVIDER=sarvam` selects the existing Sarvam adapter when voice mode is live.

## Failure and verification behavior

Connection failures before submission and rate limits with a short `Retry-After` can be retried within the configured voice retry count. A read timeout or ambiguous server failure can trigger a reviewed local follow-up message without submitting the same inference again. Credential, endpoint, unsupported model/parameter, and schema errors produce an operator notice. Redirects and cross-provider fallback from a failed Coforge request are disabled. Requests are cancellable on barge-in. The HTTP connection pool is reused and gateway cookies are excluded from inference requests.

Mocked HTTP tests exercise the provided request contract, configurable JSON response mappings, token usage, multilingual content, error handling, cancellation, and the local fallback. They cannot establish the live model ID, actual response shape, optional request parameters, streaming, or measured gateway latency. A redacted model-card example can be used to compare the contract without inference. An authorized synthetic live request is needed to confirm end-to-end compatibility. Confirm Coforge's text-processing and retention terms before any real customer use.
