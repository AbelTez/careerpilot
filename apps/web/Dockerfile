FROM node:22-alpine

WORKDIR /app

# The pnpm version comes from package.json's packageManager field.
RUN corepack enable

# Copy the lockfile too, so the image installs the resolved tree instead of
# re-resolving every dependency at build time.
COPY package.json pnpm-lock.yaml ./
RUN corepack install && pnpm install --frozen-lockfile

COPY . .

EXPOSE 3000
CMD ["pnpm", "dev"]
