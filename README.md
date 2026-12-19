# kbsync

A daily job that scrapes the support.optisigns.com help center to clean Markdown and keeps a **Gemini File Search** store in sync, uploading only what changed. **OptiBot** answers questions from that store.

![OptiBot answering "How do I add a YouTube video?" in Google AI Studio, citing the article URL](docs/ai-studio-optibot.jpg)

## How it works

- **Scrape** ([kbsync/zendesk.py](kbsync/zendesk.py), [convert.py](kbsync/convert.py)): reads every published article from the public Zendesk Help Center API, which returns the article body only, with no nav or ads. BeautifulSoup cleans the editor's HTML before `markdownify` converts it:
  - one-column NOTE/TIP tables become blockquotes;
  - split and nested bold runs are merged;
  - embedded videos become links;
  - code blocks keep their language.

  Headings and relative/`#anchor` links are kept verbatim. Each file is `data/articles/<id>-<slug>.md` and starts with `Article URL: <link>`, which the bot cites. This gives 399 articles.
- **Upload, API only** ([kbsync/sync.py](kbsync/sync.py), [gemini.py](kbsync/gemini.py)): each article becomes one File Search document. Its custom metadata holds `article_id`, the `sha256` of its Markdown, `url` and the chunk settings.
- **Delta:** each run lists the store's documents and compares hashes, giving **added / updated / skipped / deleted**:
  - a new version is uploaded before the old one is deleted, so a failure never leaves a gap;
  - deletions only happen on a full scrape;
  - the store *is* the state, so the container needs nothing saved between runs.
- **Chunking:** whitespace chunking at **400 tokens with 60 overlapping**:
  - help articles are short step-by-step sections, so 400 tokens keeps one topic per chunk, and the overlap keeps a step from being cut in half;
  - Gemini doesn't report chunk counts per document, so the logged count is an estimate (characters / 4): 399 files ≈ 2,077 chunks.

## Setup

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.sample .env                                  # set GEMINI_API_KEY (API_KEY also works)
```

## Run locally

```bash
python main.py                  # scrape + sync; exits 0 on success, 1 if any upload failed
python main.py --scrape-only    # just refresh data/articles
python ask.py "How do I add a YouTube video?"
pytest                          # 46 tests, no network or API key needed

docker build -t kbsync .
docker run --rm -e API_KEY=... kbsync main.py   # runs once, exits 0
```

Example log from a day with no changes:

```
Sync complete: added=0 updated=0 skipped=399 deleted=0 failed=0
Embedded this run: 0 files, ~0 chunks (chunking 400/60 tokens, estimated)
Store now: 399 articles, ~2077 chunks; Gemini reports 399 active documents
```

The first full run logged `added=396 skipped=3`, because 3 articles had been uploaded in a trial run.

## Daily job

The job is a **Google Cloud Run job** (`kbsync`), started by **Cloud Scheduler** every day at 03:00 UTC.
- [scripts/deploy_gcp.sh](scripts/deploy_gcp.sh) sets everything up and is safe to re-run.
- The job runs as its own least-privilege service account and reads the key from Secret Manager.
- Images are tagged by commit, and only the 2 newest are kept.

- **Job logs:** [Cloud Run → kbsync → Logs](https://console.cloud.google.com/run/jobs/details/us-central1/kbsync/logs?project=gen-lang-client-0695443323) (needs project access)
- **Log of a scheduler-started run:** [docs/cloud-run-sample.log](docs/cloud-run-sample.log) (`skipped=399`, `exit(0)`)

## The assistant

The system prompt is used word for word ([kbsync/prompt.py](kbsync/prompt.py)). AI Studio's Playground can't attach a File Search store, so OptiBot runs as an **AI Studio app** (a remix of Google's File Search demo) pointed at this store, as in the screenshot above. `ask.py` runs the same prompt, store and model (`gemini-3.8-flash`) from the command line.
