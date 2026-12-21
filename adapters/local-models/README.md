# Local model adapter

Choose **Ollama / Local API** in AI Hub. Default base URL:
`http://127.0.0.1:11434/v1`. The API key is optional by default.

1. Run a local OpenAI-compatible server (for example Ollama with its OpenAI
   compatibility endpoint).
2. Test the connection in AI Hub to discover the models that are actually
   available on the machine.
3. Add an agent from that provider with one of the discovered model IDs.

Ollama is reported as local chat-capable; audio transcription is disabled by
default because standard Ollama does not expose `/audio/transcriptions`. Enable
it only if your local gateway really supports that endpoint.
