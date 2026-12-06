# Application entry point
from app.alerts.router import router as alert_router
from app.api.situation import router as situation_router
from app.api.user import router as user_router
from app.auth.router import router as auth_router
from app.core.logger import logger
from app.integrations.router import router as integration_router
from app.api.correlation import router as correlation_router
from app.api.correlation_policy import router as correlation_policy_router
from app.api.ai import router as ai_router
from app.api.workflow import router as workflow_router
from app.alerts.model import Alert
from app.models.situation import Situation
from app.models.user import User
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.incidentmind.router import router as incidentmind_router



logger.info("CogniOps AI started successfully")



app = FastAPI(
    title="CogniOps AI",
    version="1.0.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/")
def root():
    return {"message": "CogniOps AI Backend is running"}

@app.get("/health")
def health():
    return {"status": "Healthy"}

app.include_router(user_router)
app.include_router(auth_router)
app.include_router(alert_router)
app.include_router(integration_router)
app.include_router(situation_router)
app.include_router(correlation_router)
app.include_router(ai_router)
app.include_router(workflow_router)
app.include_router(correlation_policy_router)
app.include_router(incidentmind_router)
