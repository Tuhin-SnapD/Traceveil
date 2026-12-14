## Hugging Face Space

https://huggingface.co/spaces/Tuhin-SnapD/traceveil runs this repository.
Every push to `main` is mirrored to the Space by `.github/workflows/sync-to-hf.yml`,
which authenticates with a Hugging Face trusted publisher (OIDC, no stored token)
and then triggers a rebuild.
