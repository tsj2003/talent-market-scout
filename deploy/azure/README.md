# Talent Scout on Azure

The assessment deployment runs the web UI, LangGraph worker, SQLite checkpoints and local Qwen3 4B model on one Ubuntu 24.04 VM. A static Azure public IP supplies the DNS name. Caddy obtains and renews the HTTPS certificate. The app and model listen on loopback. Live searches fetch postings from the configured Ashby boards. [Infrastructure](vm.bicep) · [Guest setup](bootstrap.sh)

The running app requires zero API keys. It reads listings and published compensation through Ashby’s public Job Posting API, and Ollama serves Qwen on the VM. Azure CLI sign-in is for deploying and managing the infrastructure. [Ashby Job Posting API](https://developers.ashbyhq.com/docs/public-job-posting-api)

Caddy also serves the two published MP4 recordings directly from a dedicated directory. The bootstrap verifies the end-to-end recording against its pinned SHA-256 before exposing it. [End-to-end Azure run](https://talent-scout-qfrx24yhisfgc.centralindia.cloudapp.azure.com/demo/agent-run.mp4) · [Graph and code walkthrough](https://talent-scout-qfrx24yhisfgc.centralindia.cloudapp.azure.com/demo/graph-walkthrough.mp4)

## Provision

Use an Azure CLI session signed into the intended credit-bearing subscription. VM compute, its managed disk and the public IPv4 address accrue charges at the subscription’s applicable rates. The default template requests two vCPUs, 8 GiB RAM and a 64 GiB Standard SSD. The region needs quota and availability for the selected size and image. The template opens incoming TCP ports 80 and 443. Azure VM Run Command manages the guest.

From the repository root, use a dedicated resource group. Supply an OpenSSH **public** key for the Ubuntu provisioning API.

```sh
region=centralindia
group=rg-talent-market-scout-demo
key_file="$HOME/.ssh/id_ed25519.pub"
az group create --name "$group" --location "$region" --output none
fqdn=$(az deployment group create --resource-group "$group" --name scout-host \
  --template-file deploy/azure/vm.bicep \
  --parameters administratorPublicKey="$(cat "$key_file")" \
  --query properties.outputs.hostname.value --output tsv)

az vm run-command invoke --resource-group "$group" --name talent-scout \
  --command-id RunShellScript --scripts @deploy/azure/bootstrap.sh --parameters "$fqdn" \
  --query 'value[].message' --output tsv
```

The bootstrap downloads pinned binary releases, the hash-locked project dependencies and a model layer of approximately 2.5 GB. It verifies SHA-256 digests before installing the binaries and weights. Dependencies and the application source come from the published assessment revision. Rerunning the bootstrap on the same guest preserves investigations and saved preferences. [Application revision](https://github.com/tsj2003/talent-market-scout/tree/8ba3076d04146cefe5e2cd1c42d37a8d14cef402) · [Dependency and model inventory](../../DEPENDENCIES.md)

## Verify and operate

With the repository’s development environment installed, run the public browser check. It completes two investigations, reloads both reviews, checks remembered currency and validates the downloaded JSON and Markdown briefs. The HTTPS address printed below is the submission link after verification succeeds.

```sh
fqdn=$(az network public-ip show --resource-group "$group" --name scout-public \
  --query dnsSettings.fqdn --output tsv)
.venv/bin/python scripts/verify_public.py "https://$fqdn/"
printf 'https://%s/\n' "$fqdn"
```

The systemd services start when the VM boots. The worker keeps its database in `/var/lib/talent-scout` on the managed OS disk. Deallocating the VM stops compute billing and makes the URL unavailable. The reserved IP and disk continue to accrue charges. Starting the same VM restores the worker at the same hostname. Deleting the VM deletes its OS disk under this template and removes the stored runs. Select a retention and backup policy before using the service for persistent work.

```sh
az vm run-command invoke --resource-group "$group" --name talent-scout \
  --command-id RunShellScript \
  --scripts 'systemctl is-active talent-scout-model talent-scout talent-scout-https' \
  --query 'value[].message' --output tsv
```
