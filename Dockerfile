# Stage 1: build the React frontend
FROM node:22-alpine AS frontend
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# Stage 2: FastAPI backend serving API + built frontend
FROM python:3.11-slim
WORKDIR /app
RUN pip install --no-cache-dir --upgrade pip
COPY backend/pyproject.toml ./backend/pyproject.toml
COPY backend/src ./backend/src
RUN pip install --no-cache-dir ./backend
# Demo furniture meshes (original, generated) so the 3D view shows real models out of the box.
# Mount an indexed 3D-FUTURE subset at /app/assets to use the real dataset instead.
RUN python -m spatialmind.sample_assets --out /app/assets/sample
COPY --from=frontend /app/frontend/dist /app/static
ENV STATIC_DIR=/app/static
EXPOSE 8000
CMD ["sh", "-c", "uvicorn spatialmind.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
