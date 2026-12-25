# langchain-factkeeper

A LangChain retriever for [Factkeeper](../../README.md), the agent memory you can audit.

```python
from langchain_factkeeper import FactkeeperRetriever

retriever = FactkeeperRetriever(url="http://127.0.0.1:8100", budget=800)
for document in retriever.invoke("Why did we choose Postgres?"):
    print(document.page_content)
    print(document.metadata["trust"])
```

It does three things that most retrievers do not:

- **You set a budget in tokens**, and not only a number of documents.
- **Each document carries its source, its day and its citation in the text itself**, and a warning
  where nobody vouches for it. They reach the model even if your prompt only joins the texts.
- **An empty list means that the memory does not know.** It never fills up with weak matches.

| Setting | Meaning |
| --- | --- |
| `url`, `token` | Where the service is. It needs no token on your own computer |
| `budget` | Most tokens to return in all, from 100 to 8,000. The default is 800 |
| `scope` | Only this project |
| `as_of` | What was true on this day. `invoke` takes it too |
| `k` | Most documents. The budget usually decides before this does. `invoke` takes it too |

`metadata["trust"]` is `approved` or `unreviewed` for a fact, and `vouched` or `unverified` for a
passage. `FactkeeperRefused` says why the service refused a question. When it does not answer at
all, you get the error of `httpx`.

## Example

[examples/cited_answers.py](examples/cited_answers.py) is a LangGraph agent in about 100 lines. It
answers from the memory only, checks that every citation exists, tries once more if not, and asks no
model when the memory knows nothing.

## Install

It is not on PyPI. From a clone of the repository:

```
uv add --editable path/to/factkeeper/integrations/langchain
```

## Test

The tests include the standard ones that LangChain has for retrievers. They need a service with
certain notes in it, so the tests of the backend start one: `uv run pytest tests/test_integrations.py`
in `backend/`.
