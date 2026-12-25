# Put the demo online

One evening of work, most of it waiting. Nothing here has been run against real accounts yet, so
expect to correct a step. [Decision 11](../docs/adr/0011-public-demo.md) says why it looks like this
and what it can cost.

You need accounts at [Google Cloud](https://cloud.google.com), [Neon](https://neon.com) and
[Vercel](https://vercel.com), and two programs: [gcloud](https://cloud.google.com/sdk/docs/install)
and [OpenTofu](https://opentofu.org/docs/intro/install/). Google wants a payment card, even for the
free allowance.

## 1. The database

1. Create a Neon project in **AWS Asia Pacific (Singapore)** with **Postgres 18**.
2. Copy the connection string with **connection pooling switched off**. The upgrade of the tables
   needs a direct connection, and the pooled address refuses the options that the service sets when
   it connects.
3. Change its beginning from `postgresql://` to `postgresql+psycopg://`. This is the address of the
   owner. Keep the rest, `sslmode=require` included.
4. Invent a long password for the service, letters and digits only, for example with
   `openssl rand -hex 24`. The address of the service is the same as above, with
   `factkeeper_service` as the user and this password.

## 2. The API at Google

Create a project that holds nothing else, and link it to your billing account. Then, in
`deploy/google/`:

```
gcloud auth login
gcloud auth application-default login
gcloud config set project YOUR-PROJECT
gcloud services enable cloudresourcemanager.googleapis.com serviceusage.googleapis.com
gcloud storage buckets create gs://YOUR-PROJECT-tofu --location=asia-southeast1 --uniform-bucket-level-access
gcloud storage buckets update gs://YOUR-PROJECT-tofu --versioning
```

Copy `terraform.tfvars.example` to `terraform.tfvars` and fill it in. `web_origin` is the address
that the web app will have at Vercel, so choose that name now. A passkey belongs to its address, and
after a change of the address nobody can sign in any more.

The service cannot start before its secrets have a value, so make their names first:

```
tofu init -backend-config="bucket=YOUR-PROJECT-tofu"
tofu apply -target="google_secret_manager_secret.this"
```

Open [Secret Manager](https://console.cloud.google.com/security/secret-manager) and add one version
to each of the three. Pasting them there keeps them out of the history of your shell.

| Secret | Value |
| --- | --- |
| `database-owner-url` | The address of the owner |
| `service-password` | The password that you invented |
| `database-service-url` | The address of the service |

Then create the rest, and read the plan before you say yes:

```
tofu apply
tofu output
```

## 3. The first deployment

1. At GitHub, create the environment `production` in the settings of the repository, allow only the
   branch `main`, and add the four variables that `tofu output` shows. None of them is a secret.
2. Start the workflow **Deploy** on the Actions page. It builds the image, upgrades the database,
   asks the new version a question, and only then sends visitors to it.

## 4. The web app at Vercel

Import the repository, and choose `frontend` as the root directory. Before the first build, set:

| Variable | Value |
| --- | --- |
| `FACTKEEPER_API_URL` | `api_url` from `tofu output` |
| `FACTKEEPER_DEMO` | `1` |

The name of the Vercel project has to give the address that you wrote into `web_origin`. From then
on Vercel builds every change of the main branch by itself.

## 5. Become the owner, and fill the memory

```
gcloud run jobs execute factkeeper-init --region=asia-southeast1 --args="invite,YOUR NAME" --wait
```

The log of this run holds a link that works once, for seven days. Open it on the device whose
passkey you want to use. Then follow [demo/README.md](../demo/README.md) from step 1, with
`FACTKEEPER_URL` set to the address of the API.

## Look at it as a stranger

- The start page answers its five examples, and the last one leads to the Inbox.
- The Inbox shows two facts and no buttons.
- `curl -i -X POST https://YOUR-API/v1/facts` with any body answers 403.
- `/health/ready` of the API says that it is ready, and names no version.

## When something is wrong

| What you see | Why | What to do |
| --- | --- | --- |
| "The API is not answering" for some seconds | It was asleep | Nothing. Reload the page |
| The same for longer | A deployment failed, or Neon has used up its hours | Look at the workflow, then at the usage page of Neon |
| "Too many people are asking right now" | More than 120 requests in this minute | Wait, or raise `FACTKEEPER_OPEN_PER_MINUTE` in `google/main.tf` |
| A mail about the budget | Somebody keeps the instance busy | `gcloud run services update factkeeper-api --region=asia-southeast1 --ingress=internal` closes it. `tofu apply` opens it again |
| A new version behaves badly | | `gcloud run services update-traffic factkeeper-api --region=asia-southeast1 --to-revisions=OLD=100`. An old version works with newer tables |

`tofu destroy` removes everything at Google. The projects at Neon and Vercel are deleted there.
