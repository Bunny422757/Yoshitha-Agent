FROM node:24-alpine
WORKDIR /app
RUN chown node:node /app
COPY --chown=node:node package*.json ./
USER node
RUN --mount=type=secret,id=dependency_ca,uid=1000,gid=1000 \
    if [ -f /run/secrets/dependency_ca ]; then export NODE_EXTRA_CA_CERTS=/run/secrets/dependency_ca; fi; \
    npm ci
COPY --chown=node:node . .
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0"]
