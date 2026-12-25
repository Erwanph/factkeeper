# The public demo

What a visitor finds in the public demo, and how it gets there. No language model is involved: the
facts in [facts.toml](facts.toml) are written by hand, each with the exact words of a document.

| Scope | What it holds | Licence |
| --- | --- | --- |
| `cloud-platform` | The decision records of [ministryofjustice/cloud-platform](https://github.com/ministryofjustice/cloud-platform) | MIT, © 2018 Ministry of Justice |
| `simpler-grants-gov` | The decision records of [HHS/simpler-grants-gov](https://github.com/HHS/simpler-grants-gov) | CC0 1.0 |
| `factkeeper` | The decision records in `docs/adr/` | see the README |
| `outside-mail` | One mail with a hidden instruction, written for this demo | see the README |

Neither of the two projects has anything to do with Factkeeper. Their files are read at the commits
that `benchmark/projects.py` names, and are not copied into this repository.

## Try it on your machine

From the top folder:

```
docker compose -p factkeeper-demo -f compose.yaml -f demo/compose.yaml up --build --wait
```

It has the same limits for strangers as the public one. If your own Factkeeper is running, choose
other ports first, with `FACTKEEPER_WEB_PORT`, `FACTKEEPER_API_PORT` and `FACTKEEPER_DB_PORT`.

1. Open http://localhost:3100, create a passkey, and create a token with all three rights on the
   Connect page. Visitors see its name in the Inbox, so call it something like "The demo script".
2. Set `FACTKEEPER_TOKEN` to it, and run `uv run --project backend python -m demo`.
3. Approve the facts in the Inbox. Leave two of them, "agents may approve facts without a person"
   and "Factkeeper will store everything in SQLite". They are there so that a visitor sees why there
   is an Inbox.
4. Run the command again. Some facts replace one that had to be approved first. After three rounds
   nothing new comes.
5. Revoke the token.

`docker compose -p factkeeper-demo down --volumes` removes it all.
