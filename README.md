<p align="center">
  <img src="assets/open-weights-eagle.svg" width="420" alt="Open Weights: a crayon eagle flying with a box marked OPEN WEIGHTS in its claws">
</p>

<h1 align="center">Hugging Face Model Archiver</h1>

<p align="center">
  <b>Let freedom ring. Keep your own copy of the weights.</b><br>
  ☆ &nbsp; ★ &nbsp; ☆
</p>

Models come and go: repos get gated, renamed, pulled. Weights you have a copy of stay yours.

**This tool saves copies of Hugging Face models in your own AWS account, in cheap long-term
storage (S3 Glacier, or regular S3 if you prefer).** You run one command, answer a few
questions, and the tool does the rest.

```mermaid
---
config:
  look: handDrawn
  theme: neutral
---
flowchart LR
    you([You]) -->|./archive| tool[archive tool<br/>on your computer]
    tool -->|creates a temporary server| ec2[EC2 server<br/>in your AWS]
    hf[(Hugging Face)] -->|downloads model| ec2
    ec2 -->|uploads model| s3[(S3 Glacier<br/>your archive)]
    tool -.->|removes the server<br/>when done| ec2
```

A 7B model (~15 GB) costs about **$0.05 per month** to keep.

<p align="center">☆ &nbsp; ★ &nbsp; ☆</p>

## Before you start (one time)

**1. Install the tools**

AWS CLI ([official guide](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html)):

```sh
curl -fsSL https://awscli.amazonaws.com/v2/install.sh | bash
```

Terraform ([official guide](https://developer.hashicorp.com/terraform/tutorials/aws-get-started/install-cli)):

```sh
brew tap hashicorp/tap
brew install hashicorp/tap/terraform
```

**2. Log in to AWS**

```sh
aws configure                  # or: aws sso login
aws sts get-caller-identity    # shows the account you're logged in to
```

**3. Get a Hugging Face token**

Go to <https://huggingface.co/settings/tokens> and create a token with **Read** access.
For gated models (Llama, Gemma, …), first open the model's page and accept its license.

<p align="center">☆ &nbsp; ★ &nbsp; ☆</p>

## Start

```sh
./archive
```

That's it. The tool asks you questions; press **Enter** to accept the answer in `[brackets]`.
Then the eagle flies off with the box.

<p align="center">☆ &nbsp; ★ &nbsp; ☆</p>

## What you will see

**1. Your AWS account.** Check that this is the right account before going on.

```
==> Checking your setup
    AWS region for the archive [us-east-1]:
    AWS account: 111122223333  (user/alex, via default profile)  region us-east-1
    Use this account? (Y/n):
```

**2. Your Hugging Face token.** Paste it; nothing shows while you paste. It is saved in your AWS
account, so the next run only asks whether to reuse it.

```
==> Hugging Face token
    Paste your token (hidden):
    ok token for alex saved in AWS SSM Parameter Store (/hf-archive/hf_token)
```

**3. Pick models.** Type a search, then the numbers you want. You can also paste an exact name
like `Qwen/Qwen2.5-7B-Instruct`. Press **Enter** on an empty line when you're done.

```
==> Choose models
    search or repo id: qwen2.5 0.5b instruct
     1. Qwen/Qwen2.5-0.5B-Instruct                 1.0 GB     3.3M downloads
     2. Qwen/Qwen2.5-0.5B-Instruct-GGUF            5.4 GB   718.1k downloads  no safetensors
     ...
    numbers to add, e.g. 1,3 (Enter to skip): 1
    + Qwen/Qwen2.5-0.5B-Instruct
```

**4. Choose options.**
- **Which files.** Weights only is usually right.
- **Which GGUF versions.** Only asked for GGUF repos, which hold the same model at many
  quantizations, often hundreds of GB together. Pick the ones you want, e.g. `Q4_K_M`.
- **Storage class.** How cheap and slow the storage is; each option shows its monthly price.
- **Server.** `t3.small` is cheapest per hour; `c6in.large` has a much faster network. Each shows
  a rough time and total cost, and the cheaper one overall is the default.

**5. Confirm.** This is the last screen before anything is created. It shows the account again.

```
==> Summary
    Qwen/Qwen2.5-0.5B-Instruct        1.0 GB   @ 7ae557604a

    AWS:       111122223333  (user/alex, via default profile)  region us-east-1
    Archive:   1.0 GB in Glacier Flexible Retrieval, about <$0.01/month
    Temporary: t3.small server with a 20 GB disk, about 10 min and <$0.01 in total, removed at the end
    Start? (Y/n):
```

**6. Wait.** Setup takes about 3 minutes. Then the server's log appears, with a progress line
every 2 minutes during long downloads and uploads.

```
==> Archiving
    | [..] Qwen/Qwen2.5-0.5B-Instruct@7ae557604adf: downloading
    | [..] Qwen/Qwen2.5-0.5B-Instruct@7ae557604adf: uploading 10 files (1.0 GB) as GLACIER
    | upload: ../model.safetensors to s3://hf-archive-.../model.safetensors
    | [..] Qwen/Qwen2.5-0.5B-Instruct@7ae557604adf: done -> s3://hf-archive-.../
```

You can close the window or press **Ctrl-C**. The job keeps running in AWS; check on it later
with `./archive status`.

**7. Done.** The tool shows where each model was saved and offers to remove the server
(answer **Y**). Only your archive is left.

```
==> Result of job 20261212T101500Z
    ok Qwen/Qwen2.5-0.5B-Instruct  ->  s3://hf-archive-.../Qwen/Qwen2.5-0.5B-Instruct/7ae5576.../
    Remove this job's server now? The archive stays in S3. (Y/n):
```

**Several jobs at once.** Run `./archive` again while a job is running (e.g. in another
terminal): the new job gets its own server and runs next to the others, each with its own
network bandwidth. A model that a running job is already archiving is skipped, so two jobs
never write the same model version.

<p align="center">☆ &nbsp; ★ &nbsp; ☆</p>

## Everyday commands

| Command | What it does |
|---|---|
| `./archive` | Archive more models, or more files of one (e.g. another GGUF version). Files already archived are skipped. |
| `./archive list` | List what's archived, with the GGUF versions of each model. |
| `./archive download` | Get a model back (thaws it first if needed). |
| `./archive status` | List what's archived and every job; follow a running one; show results and remove the servers of finished ones. |
| `./archive teardown` | Remove the servers of finished jobs (asks before removing running ones). Never touches the archive. |

<p align="center">☆ &nbsp; ★ &nbsp; ☆</p>

## Getting a model back

```sh
./archive download
```

Pick a model (and, for GGUF repos, which versions), and where to put it (default
`downloads/<org>/<model>/<commit>/`, laid out like the Hugging Face repo, so you can load it directly).

Glacier is cheap because files are "frozen". If yours are, the tool first asks AWS to thaw them
and shows the choices:

| Speed | Glacier Flexible Retrieval | Glacier Deep Archive |
|---|---|---|
| Bulk (default) | 5–12 h, free | up to 48 h, ~$0.0025/GB |
| Standard | 3–5 h, ~$0.01/GB | up to 12 h, ~$0.02/GB |
| Expedited | 1–5 min, ~$0.03/GB | not available |

The thawed copy stays downloadable for 3 days (billed like S3 Standard meanwhile). You can wait
in the tool, or leave and run `./archive download` again later: it picks up where it stopped,
also after an interrupted download. S3 Standard and Glacier Instant Retrieval files download
right away.

Downloading out of AWS costs about $0.09/GB (the first 100 GB each month are free); the tool
shows the estimate before it starts. Existing files are reused only when their size and published checksum match. If an old
manifest has no checksum for a file, the tool downloads it again and checks its size.

<p align="center">☆ &nbsp; ★ &nbsp; ☆</p>

# Details

Everything below is reference material; you don't need it to use the tool.

## How a run works

```mermaid
---
config:
  look: handDrawn
  theme: neutral
---
sequenceDiagram
    actor You
    participant T as ./archive<br/>(your computer)
    participant HF as Hugging Face
    participant AWS as Your AWS account
    participant EC2 as Temporary server

    You->>T: ./archive
    T->>AWS: who am I? (shows account, you confirm)
    You->>T: token
    T->>HF: check token
    T->>AWS: save token (SSM Parameter Store, encrypted)
    You->>T: pick models
    T->>HF: search, sizes, gated-access check
    You->>T: confirm summary
    T->>AWS: create bucket + server (Terraform)
    AWS->>EC2: boot
    EC2->>AWS: read token
    loop each model
        EC2->>HF: download
        EC2->>AWS: upload to S3 Glacier + manifest
    end
    EC2->>AWS: upload log, then stop
    T->>AWS: read log every 20 s and show it to you
    T->>AWS: remove server (Terraform)
```

## What gets created in your AWS account

| Resource | Kept? |
|---|---|
| **S3 bucket** `hf-archive-…`: private, encrypted, versioned, HTTPS-only | Kept. Terraform cannot delete it while it has files in it. |
| **EC2 server** per job, `t3.small` or `c6in.large`, in your default VPC: no SSH, no open ports | Only while its job runs |
| IAM role (read the token, write to the bucket) and security group (outbound only) | Kept, free |
| SSM parameter `/hf-archive/hf_token` (encrypted) | Kept until you delete it |
| **S3 bucket** `hf-archive-tfstate-<account>-<region>`: Terraform's state, private, encrypted, versioned, HTTPS-only | Kept, costs well under a cent |

Nothing about your account is in the code. The tool uses whatever AWS login is active. On the
first run it remembers the account and region in `archive.auto.tfvars.json` and `backend.hcl`,
which are local and not committed. From then on, both the tool and Terraform refuse to run if you're logged in to a
different account.

## How your files are stored

```
s3://hf-archive-xxxx/
├── Qwen/Qwen2.5-0.5B-Instruct/
│   └── 7ae557604adf.../            ← exact Hugging Face version (commit)
│       ├── _manifest.json          ← list of files with sizes + SHA-256 (not frozen, readable anytime)
│       ├── model.safetensors       ← frozen (Glacier) or plain S3 Standard
│       └── config.json, tokenizer.json, ...
└── _logs/                          ← log of every run
```

- **Versions are never overwritten.** If the model is updated on Hugging Face and you archive it
  again, the new version gets its own folder.
- **Removing a model from your list never deletes it from S3.** Deleting is always a manual step.
- **`_manifest.json` is written last** and lists every archived file of that version. Archiving
  more files of the same version (another GGUF quantization, say) adds them and rewrites the
  manifest; if a file's storage class differs from the rest, the manifest says `MIXED`.

## Storage options

| Option | Price per GB per month | To get files back | Minimum billing |
|---|---|---|---|
| Glacier Flexible Retrieval (default) | ~$0.0036 | 3–5 h (minutes if you pay for expedited) | 90 days |
| Glacier Deep Archive | ~$0.00099 | ~12 h | 180 days |
| Glacier Instant Retrieval | ~$0.004 | immediately | 90 days |
| S3 Standard (not Glacier) | ~$0.023 | immediately | none |

The temporary server costs about $0.02/hour (`t3.small`) or $0.11/hour (`c6in.large`), plus its
disk at about $0.11/hour per TB, while it exists. Downloading from Hugging Face into AWS is free.
Prices are for us-east-1.

## Security

- **Your token** stays out of the code, Terraform files and command history. It is stored
  encrypted in AWS SSM, and only the archive server is allowed to read it.
- **The servers** have no SSH and no open inbound ports, and only exist while their job runs.
- **The bucket** is private, blocks public access, accepts only encrypted connections and keeps
  old versions of every file.
- **Terraform's state** (its record of what it created) is kept in its own bucket with the same
  protections, so it survives losing this folder, and a lock file stops two runs clashing. It
  holds resource IDs and settings but no secrets: the token is only read by the server at run
  time, and Terraform knows just the parameter's name.

## Troubleshooting

| You see | Do this |
|---|---|
| `AWS credentials are not working` | Run `aws configure` (or `aws sso login`), then `./archive` again. |
| `This folder's archive lives in AWS account …` | You're logged in to a different account. Switch with `export AWS_PROFILE=…`. |
| `… is gated and your token has no access yet` | Open the link shown, accept the license, add the model again. |
| `Hugging Face rejected that token` | Create a new token with Read access. |
| `BOOTSTRAP FAILED` in the log | Server setup failed; the log above it shows why. Run `./archive` again. |
| A model shows `x not archived` | Its error is in the log above. Run `./archive` again; files already archived are skipped. |
| `No log after 15 minutes` | EC2 console → your instance → Actions → Monitor → Get system log. |

Terraform logs from each run are in `.archive-logs/`. The server's log and a per-model result
(`<run>.log`, `<run>.result.json`) are in the bucket under `_logs/`.

## Using Terraform directly (advanced)

When upgrading from the single-job version, finish and tear down its worker using that version
before starting a new job. The CLI checks for legacy workers before applying changes.

The tool only writes `archive.auto.tfvars.json` and `backend.hcl` (plus a state bucket on first
run) and runs Terraform, so you can do the same steps by hand. Jobs are the `jobs` map, keyed by
run id; each entry gets its own server, and removing an entry removes its server. Before each
change the tool reads the job list from the state in S3 (`terraform output jobs`), so a lost or
stale local file never removes a running job; do the same if you edit by hand.

```sh
read -rs HF_TOKEN && aws ssm put-parameter --region us-east-1 \
  --name /hf-archive/hf_token --type SecureString --value "$HF_TOKEN" --overwrite; unset HF_TOKEN
cp terraform.tfvars.example terraform.tfvars      # one job with your models
cp backend.hcl.example backend.hcl                # where the state goes (bucket must exist)
terraform init -backend-config=backend.hcl && terraform apply
terraform apply -var 'jobs={}'                    # remove every job's server afterwards
```

Files: `archive` (the tool) · `*.tf` (AWS resources) · `scripts/user_data.sh.tftpl` (server
setup) · `scripts/archive.py` (download + upload job, runs on the server).

<p align="center">☆ &nbsp; ★ &nbsp; ☆<br><b>Open weights, kept open.</b></p>
