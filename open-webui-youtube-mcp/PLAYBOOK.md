# Summarize and Search YouTube Videos with MCP and RAG in Open WebUI

> Add a tool server that reads, archives and searches video transcripts, with timestamped citations, on your own hardware

## Table of Contents

- [Overview](#overview)
- [Instructions](#instructions)
- [Troubleshooting](#troubleshooting)

---

## Overview

## Basic idea

This playbook is a companion to [Chat with LLMs Using Open WebUI and Ollama](https://build.nvidia.com/spark/open-webui). It adds a tool server to that setup: a small MCP (Model Context Protocol) server that downloads the transcript of a YouTube video, keeps it in a local archive, and makes the whole archive searchable by meaning.

The model gets two tools and decides which one a question needs:

* **`get_youtube_transcript`** returns the complete transcript of one video as one-minute passages marked `[mm:ss]`. This is the long-context pattern, for summaries and questions about one video.
* **`search_transcripts`** returns the passages closest in meaning to a question, across every archived video and across languages. Each comes with a link to that second of the video. This is the retrieval-augmented generation (RAG) pattern.

Everything runs on your hardware platform except the transcript download: the chat model, the embedding model, the archive and the search.

## What you'll accomplish

You'll run the MCP server and a small embedding server next to your existing Open WebUI container, connect the MCP server to Open WebUI, and create a **YouTube analyst** model that uses both tools. Then you'll summarize a video with timestamped citations and search your archive in a different language than the video.

The setup includes:

- An MCP server (Streamable HTTP) built from one Python file, with no published ports
- A dedicated Ollama container that serves the multilingual embedding model `bge-m3`
- A transcript archive in a single SQLite file on a Docker volume
- A private Docker network that connects Open WebUI to its tools

## What to know before starting

**Required:**

- Completion of the [Chat with LLMs Using Open WebUI and Ollama](https://build.nvidia.com/spark/open-webui) playbook, including the administrator account and a downloaded model
- Basic familiarity with terminal and Docker commands
- Copying files to your hardware platform with `scp`

**Optional:**

- Familiarity with MCP tool servers, RAG and embeddings

## Supported hardware platforms

| Hardware platform | OS | Memory | Recommended default local settings | Multi-node capable hardware |
| :---- | :---- | :---- | :---- | :---- |
| **DGX Spark** | DGX OS (Linux) | 64GB or 128GB Unified Memory | Open WebUI + Ollama container from the base playbook; `yt-mcp` and `ollama-embed` containers on the `open-webui-tools` network; embedding model `bge-m3` | — |
| **Dell Pro Max with GB10** | NVIDIA DGX OS 7 | 128GB Unified Memory | Same as DGX Spark | — |

> [!NOTE]
> Dell Pro Max with GB10 uses the same NVIDIA GB10 Grace Blackwell Superchip as DGX Spark and ships with NVIDIA DGX OS. The MCP server and its tools were tested on DGX Spark; this playbook has not been run separately on Dell Pro Max with GB10.

## Prerequisites

**Hardware requirements**

- Supported hardware platform — see Supported hardware platforms matrix above
- Disk space for the embedding server image (about 2.5 GB download), the `bge-m3` model (1.2 GB) and the MCP server image (a few hundred MB)

**Software requirements**

- Open WebUI from the base playbook, running as the container `open-webui` (`docker ps`)
- A model that supports tool calling, downloaded in Open WebUI. For DGX Spark, the base playbook's **Agent-ready Models** tab recommends `qwen3.6:35b-a3b`
- Docker access without sudo (see the base playbook)
- Network access from the hardware platform to Docker Hub, PyPI, the Ollama model registry and YouTube

## Ancillary files

All required assets are in the `yt-mcp` folder next to this playbook:

- `yt-mcp/server.py` — the MCP server: transcript download, archive, embeddings, search and the two tools, in one file of 252 lines
- `yt-mcp/Dockerfile` — builds the server image from `python:3.12-slim` with three pinned packages: FastMCP 4.2.6, youtube-transcript-api 1.2.5 and numpy 2.5.5

## Time & risk

- **Estimated time:** 30 MIN, plus download time for the embedding server image and the `bge-m3` model
- **Risk level:** Low
  - Your Open WebUI container is not recreated or reconfigured. It is only attached to one additional Docker network
  - The new containers publish no ports, so nothing new is reachable from outside the hardware platform
  - YouTube limits automated transcript requests and may block your public IP address for a while (see Troubleshooting)
- **Rollback:** Remove the two containers, their volumes, the image and the network, and delete the connection and the model in Open WebUI (see Step 12). Your chats, your models and the base playbook's container are not affected.
- **Last Updated:** 12/01/2026
  - First version: MCP server with a long-context tool and a RAG tool for the Open WebUI playbook setup
- **Validation:** The MCP server, its image and the Open WebUI steps were tested on DGX Spark. Steps 4 to 7 (the Docker network and the separate embedding server) are specific to this setup and haven't yet been run end to end on a fresh install.

## Resources

- [Chat with LLMs Using Open WebUI and Ollama](https://build.nvidia.com/spark/open-webui) (base playbook)
- [Open WebUI: Model Context Protocol (MCP)](https://docs.openwebui.com/features/extensibility/mcp)
- [Model Context Protocol](https://modelcontextprotocol.io)
- [FastMCP](https://gofastmcp.com)
- [youtube-transcript-api](https://pypi.org/project/youtube-transcript-api/)
- [bge-m3 in the Ollama library](https://ollama.com/library/bge-m3)

## Instructions

> [!TIP]
> Run the commands on your hardware platform, in a terminal opened through NVIDIA Sync or on its desktop, unless a step says otherwise.

## Step 1. Confirm that Open WebUI is running

```bash
docker ps --filter "name=^open-webui$" --format '{{.Names}}  {{.Image}}  {{.Status}}'
```

**Success:** a line such as `open-webui  ghcr.io/open-webui/open-webui:ollama  Up 2 hours`.

If nothing is printed, start Open WebUI from NVIDIA Sync or with `docker start open-webui`, then check again.

## Step 2. Copy the server files to your hardware platform

On your laptop, in the folder that contains this playbook, copy the `yt-mcp` folder to your home folder on the hardware platform:

```bash
scp -r yt-mcp <username>@<hostname>:~/
```

Replace `<username>` and `<hostname>` with the values you use to connect to your hardware platform over SSH.

Then, on the hardware platform, confirm that both files arrived intact:

```bash
(cd ~ && sha256sum yt-mcp/server.py yt-mcp/Dockerfile)
```

**Success:**

```
ca904c7dbe3092c147fcf7976d5f8b84b85ba99430be37def0c855cd302bee8f  yt-mcp/server.py
6aa043eb07a8e8118a3a79f9531b8cb35e63aaffbb3ede7f8c0e84b9ebd317fa  yt-mcp/Dockerfile
```

## Step 3. Build the MCP server image

```bash
docker build -t yt-mcp:0.1.0 ~/yt-mcp
```

The build installs the three pinned packages on `python:3.12-slim` and checks that they import. All of them ship ready-made ARM64 wheels, so nothing is compiled. Confirm the result:

```bash
docker image inspect yt-mcp:0.1.0 --format '{{.Architecture}}'
```

**Success:** `arm64`

## Step 4. Create a private network for Open WebUI and its tools

```bash
docker network create open-webui-tools
docker network connect open-webui-tools open-webui
```

Containers on the same user-defined Docker network can reach each other by name. Open WebUI keeps its existing network and port. Docker reconnects it to `open-webui-tools` every time the container starts, including when NVIDIA Sync starts it.

Check the result:

```bash
docker inspect open-webui --format '{{range $name, $net := .NetworkSettings.Networks}}{{$name}} {{end}}'
```

**Success:** `bridge open-webui-tools`

## Step 5. Start the embedding server and download bge-m3

> [!NOTE]
> The Open WebUI container already includes Ollama, but that Ollama only accepts connections from inside its own container: the `:ollama` image starts `ollama serve` without setting `OLLAMA_HOST`, so it listens on 127.0.0.1. Rather than recreate your Open WebUI container, this playbook adds a small, dedicated embedding server.

```bash
docker run -d --gpus=all --restart unless-stopped \
  --network open-webui-tools \
  -v ollama-embed:/root/.ollama \
  --name ollama-embed ollama/ollama
```

Wait a few seconds for the server to start, then download the embedding model (1.2 GB):

```bash
docker exec ollama-embed ollama pull bge-m3
```

Test the model from inside the Open WebUI container, with a German and an English question that mean the same thing:

```bash
docker exec open-webui curl -s http://ollama-embed:11434/api/embed \
  -d '{"model":"bge-m3","input":["Wie lange hält ein Akku?","How long does a battery last?"]}' \
  | python3 -c 'import json,sys; e=json.load(sys.stdin)["embeddings"]; print(len(e), "vectors,", len(e[0]), "dimensions, similarity", round(sum(a*b for a,b in zip(e[0],e[1])),2))'
```

**Success:** `2 vectors, 1024 dimensions, similarity 0.9`. The similarity may differ slightly. The two questions share no words but land close together, which is what makes search work across languages.

## Step 6. Start the MCP server

```bash
docker run -d --restart unless-stopped \
  --network open-webui-tools \
  -e OLLAMA_URL=http://ollama-embed:11434 \
  -e EMBED_MODEL=bge-m3 \
  -v yt-mcp:/data \
  --name yt-mcp yt-mcp:0.1.0
```

The archive lives in the `yt-mcp` volume, at `/data/transcripts.db`. Check that the server started:

```bash
docker logs yt-mcp 2>&1 | grep "Uvicorn running"
```

**Success:** `INFO:     Uvicorn running on http://0.0.0.0:8000 (Press CTRL+C to quit)`

If nothing is printed, wait a few seconds and run the command again.

## Step 7. Check that Open WebUI can reach the MCP server

This command sends the MCP handshake (`initialize`) from inside the Open WebUI container. It's the same request Open WebUI makes when it connects.

```bash
docker exec open-webui curl -s http://yt-mcp:8000/mcp \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"check","version":"1"}}}' \
  | grep -o '"serverInfo":{[^}]*}'
```

**Success:** `"serverInfo":{"name":"youtube-transcripts","version":"4.2.6"}`

## Step 8. Add the MCP server to Open WebUI

Open Open WebUI in your browser the same way as in the base playbook: `http://localhost:12000` through NVIDIA Sync, or `http://localhost:8080` on the desktop. Sign in with your administrator account.

- Open **Admin Settings → Integrations**.
- Under **External Tool Servers**, click **+**.
- Fill out the form with these values:
  - **Type:** MCP Streamable HTTP
  - **Name:** YouTube transcripts
  - **Connection ID:** `yt`
  - **URL:** `http://yt-mcp:8000/mcp`
  - **Auth:** None
- Click **Save**.

**Success:** **YouTube Transcripts** appears under **External Tool Servers** with its switch on.

> [!NOTE]
> **Auth: None** is safe here, because the MCP server publishes no port. Only containers on the `open-webui-tools` network can reach it.
>
> Open WebUI shows a notice that MCP support is experimental. MCP is used on purpose, so that the same server also works with other MCP clients.

## Step 9. Create the YouTube analyst model

In Open WebUI, go to **Workspace → Models** and click **Create**. Fill in:

- **Name:** YouTube analyst
- **Base model:** a model that supports tool calling, for example `qwen3.6:35b-a3b` from the base playbook's **Agent-ready Models** tab
- **Tools:** check **YouTube transcripts**
- **Builtin Tools:** switch off, so that the model chooses only between the two YouTube tools
- **System prompt:**

```
You help users work with YouTube videos.
- For one video (summary, analysis, quotes, questions about it), call get_youtube_transcript with the link.
- For questions across videos ("what was said about X?", "where is Y mentioned?"), call search_transcripts.
- Base every statement on the tool output and cite the [mm:ss] time or the link. If the tool output does not contain the answer, say so. Never invent content.
- Answer in the user's language, even when the transcript is in another language.
- In a YouTube link, only the video id matters. Ignore all other link parameters (such as pp= or si=), never decode them, and don't speculate about the user.
```

Leave **Function Calling** at its default, which is native in current Open WebUI versions. Click **Save**.

> [!TIP]
> Transcripts are long. A one-hour talk is roughly 50,000 characters, which fits into the base playbook's recommended minimum context window of 32K tokens. For videos longer than about an hour, use 64K or more.

## Step 10. Summarize a video and search the archive

Start a new chat and select **YouTube analyst**.

1. Ask `Summarize https://www.youtube.com/watch?v=<video-id>`, using a video that has captions.
   The chat shows that the model called **yt_get_youtube_transcript**; Open WebUI puts the connection ID in front of tool names. Click **View Result**. The header says `from YouTube, now saved to the archive`, and the summary cites `[mm:ss]` times.
2. Ask the same in a new chat. This time the header says `from the archive (YouTube was not contacted)`.
3. Ask across the archive in a different language than the video. For a German video, for example: `Search the archive: what was said about <topic>?`
   The model calls **yt_search_transcripts** and cites links such as `https://youtu.be/<video-id>?t=60`, which open the video at that second.

> [!TIP]
> Each video is downloaded from YouTube only once. Repeated questions are answered from the archive, which keeps the number of requests to YouTube low.
>
> Paste clean links such as `https://youtu.be/<video-id>`. A link copied from YouTube's search results also carries the search words in its `pp=` parameter, and the model sees everything you paste.

## Step 11. Next steps

- **Scale up.** The containers run unchanged on larger systems. What changes is the chat model you can run and how many people can use it at once.
- **Grow the archive.** A search compares the question with every stored passage, which takes milliseconds for thousands of passages. When the archive outgrows memory, replace the `_search` function with a vector database such as pgvector or Qdrant.
- **Search your own content.** The YouTube download is a single function (`_fetch_blocks`). Point it at another source of timestamped text, such as meeting transcripts or training-video subtitles, and the archive, search and citations work unchanged.
- **Avoid YouTube blocks.** youtube-transcript-api can route requests through a proxy (`GenericProxyConfig`, `WebshareProxyConfig`).
- **Reuse the server.** Any MCP client that supports Streamable HTTP can connect to the same server.

## Step 12. Cleanup and rollback

Use these steps to remove everything this playbook added. Cleanup is optional rollback—not required to finish the playbook.

> [!WARNING]
> These commands permanently delete the transcript archive and the embedding model.

1. In Open WebUI, delete the **YouTube analyst** model (**Workspace → Models**) and the **YouTube transcripts** connection (**Admin Settings → Integrations**).

2. Remove the two containers:

```bash
docker rm -f yt-mcp ollama-embed
```

3. Detach Open WebUI from the network, then remove the network:

```bash
docker network disconnect open-webui-tools open-webui
docker network rm open-webui-tools
```

4. Remove the volumes, which hold the archive and the embedding model:

```bash
docker volume rm yt-mcp ollama-embed
```

5. Remove the images. Keep `ollama/ollama` if you use it for anything else.

```bash
docker rmi yt-mcp:0.1.0 ollama/ollama
```

6. Remove the server files:

```bash
rm -r ~/yt-mcp
```

## Troubleshooting

## Common issues

| Symptom | Cause | Fix |
|---------|-------|-----|
| Tool result: `ERROR: could not get a transcript … RequestBlocked` or `IpBlocked` | YouTube is limiting or blocking requests from your public IP address | Wait, because blocks wear off over time. Avoid repeated fetches; questions about archived videos don't contact YouTube. For regular use, configure a proxy in youtube-transcript-api |
| Tool result: `ERROR: video … has no usable captions` | The video has no captions | Choose a video with captions (the **CC** button in the YouTube player) |
| Tool result: `SEARCHABLE IN ARCHIVE: NO, embedding failed (…)` | The embedding server isn't running, or `bge-m3` is missing | Check `docker ps --filter name=ollama-embed` and `docker exec ollama-embed ollama list`, then repeat Step 5. Reading the video again indexes it automatically |
| Tool result: `ERROR: the archive has no searchable passages yet` | No video has been read yet | Summarize a video first, then search |
| Step 6 prints no `Uvicorn running` line | The server is still starting, or it stopped | Wait a few seconds and repeat; otherwise check `docker logs yt-mcp` |
| Step 7 prints nothing | Open WebUI isn't on the `open-webui-tools` network, or `yt-mcp` isn't running | Repeat the check in Step 4, and check `docker ps --filter name=yt-mcp` |
| Saving the connection fails, or the tools don't appear in the model editor | Wrong connection type or URL | Set **Type** to **MCP Streamable HTTP** and the URL to `http://yt-mcp:8000/mcp`, then run Step 7 |
| The model answers without calling a tool | The tools aren't attached to the model, or the model doesn't support tool calling | Check **Tools** in the model settings (Step 9), and use an agent-ready model |
| The summary covers only the beginning of a long video | The context window is too small, or the tool result says `WARNING: TRUNCATED` (over 400,000 characters) | Raise the context window. For very long videos, ask focused questions that use `search_transcripts` |
| `Conflict. The container name "/yt-mcp" is already in use` | Step 6 was run twice | Run `docker rm -f yt-mcp`, then repeat Step 6. The archive in the `yt-mcp` volume is kept |
| Permission denied on `docker` commands | Your user isn't in the docker group | Follow the Docker permissions step of the base playbook |

> [!NOTE]
> DGX Spark uses Unified Memory Architecture (UMA): the CPU and GPU share one memory pool. If you hit memory pressure while a large chat model and the embedding model are both loaded, flush the buffer cache with:
> ```bash
> sudo sh -c 'sync; echo 3 > /proc/sys/vm/drop_caches'
> ```

---

*This playbook follows the format of the NVIDIA DGX Spark playbooks. It is an independent contribution, not an official NVIDIA or Dell document.*
