# YouTube transcripts for Open WebUI, with MCP and RAG

An MCP server that lets a model in Open WebUI read YouTube transcripts and search across every video it has read. It runs next to Open WebUI on a DGX Spark. The transcript download is the only thing that leaves the machine.

| Tool | Returns | Pattern |
|---|---|---|
| `get_youtube_transcript(url)` | The whole transcript of one video, as one-minute passages marked `[mm:ss]` | Long context |
| `search_transcripts(query)` | The closest passages across all saved videos, in any language, each with a link to the exact second | RAG |

Every transcript is stored as one-minute passages in one SQLite file, each with a vector for its meaning (`bge-m3` through Ollama). Reading a video returns all of its passages, and searching returns the closest ones. Each video is fetched from YouTube once and then served from the archive.

**Setup:** follow [PLAYBOOK.md](PLAYBOOK.md). It's a companion to NVIDIA's [Open WebUI playbook](https://build.nvidia.com/spark/open-webui), in the same format, and takes about 30 minutes. The whole server is one file, [`yt-mcp/server.py`](yt-mcp/server.py).

**Design choices**

- It uses original-language captions only, never machine translations.
- Errors go back to the model with an instruction not to invent content, and every answer cites the second it came from.
- There's no vector database: searching a few thousand passages is one numpy matrix product. Replace `_search` with pgvector or Qdrant when the archive outgrows memory.

**Status:** the server and the Open WebUI integration were tested on DGX Spark with Open WebUI v0.13.4. The playbook's Docker network steps (4–7) haven't yet been run end to end. YouTube may rate-limit transcript requests by IP address.
