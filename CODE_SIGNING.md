# Code signing policy

BigFatFish (大肥鱼) is a Windows desktop pet application whose source code is developed in the public GitHub repository [ny910713/BigFatFish](https://github.com/ny910713/BigFatFish).

**Free code signing provided by SignPath.io, certificate by SignPath Foundation.**

## Signing scope

- The signing request covers the `BigFatFish.exe` executable of the official Windows release built from this repository.
- We do not submit local developer builds, user-created actions, third-party runtimes, or other people's binaries for signing.
- The source code is licensed under the MIT License (see [LICENSE](LICENSE)). Third-party runtimes, models and artwork retain their own licenses and terms, as noted in [NOTICE](NOTICE) and the asset folders.

## Build and approval process

- Release binaries are built from the source code in this repository, on GitHub-hosted runners in a GitHub Actions workflow.
- Signing requests are created by the workflow and approved manually for each release by a project approver.
- Signed artifacts are downloaded from SignPath and published in the corresponding official GitHub Release.
- A new build is required for every change. No local or modified binary is substituted for the signed artifact.

## Team roles

- **Authors / committers:** [@ny910713](https://github.com/ny910713) (repository owner and sole current contributor).
- **Reviewers:** [@ny910713](https://github.com/ny910713). Changes from non-committers require review by a maintainer before merge.
- **Signing approvers:** [@ny910713](https://github.com/ny910713). Every signing request requires manual approval by a project approver.
- Contributors with write or signing access are required to use multi-factor authentication for both GitHub and SignPath.

## Privacy policy

The application stores its data locally. When the optional online API is disabled, it makes no network requests for chats other than the local llama.cpp process. If the user explicitly enables an online API, the relevant chat content is sent to the service provider configured by that user. The full description of local data and network behavior is in [Data and Privacy](README.md#数据与隐私).

## Verification

After signing starts, a release executable can be checked with Windows File Properties → Digital Signatures, or with:

```powershell
Get-AuthenticodeSignature .\BigFatFish.exe
```

The signer will be shown as SignPath Foundation on releases signed through this policy.

## Current status

The project is preparing its SignPath Foundation application. No release has been signed through SignPath Foundation yet; this file will be updated when signing is enabled.
