#!/bin/sh
# Build the React platform in a throwaway Node container and publish it to nginx (/app/).
set -e
cd "$(dirname "$0")"
docker run --rm -v "$PWD":/app -w /app node:22-alpine sh -c "npm install --no-audit --no-fund --loglevel=error && npm run build"
rm -rf /var/www/opportunity-navigator/app/*
mkdir -p /var/www/opportunity-navigator/app
cp -r dist/* /var/www/opportunity-navigator/app/
cp ../index.html /var/www/opportunity-navigator/index.html
cp ../public/* /var/www/opportunity-navigator/   # favicons
echo "deployed: https://opportunity-navigator.kvark.uz/app/"
