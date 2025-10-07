FROM node:20-alpine

WORKDIR /app

# Install deps first using package.json only (no lockfile needed for starter)
COPY apps/ui/package.json /app/package.json
RUN npm install

# Copy the rest
COPY apps/ui /app

# Build and run
RUN npm run build
EXPOSE 3000
CMD ["npm", "run", "start"]
