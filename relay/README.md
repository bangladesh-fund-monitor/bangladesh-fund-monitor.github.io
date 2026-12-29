# Live relay (optional)


Without this, prices refresh about every 5 to 15 minutes through GitHub. With it, they are under a minute old while someone has the page open.

1. Sign in at https://dash.cloudflare.com (a free account is enough).
2. Workers & Pages → Create → Worker. Paste `worker.js` in place of the sample code and deploy.
3. Copy the address it gives you (it ends in `.workers.dev`) into `site/index.html`, in the line `<meta name="live-source" content="">`.
