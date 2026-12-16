from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import settings
from app.api.v1 import auth, users, buffer, media, campaigns, publications, settings as settings_api, ai
from app.api.v1 import blog_writer_sites, blog_writer_articles
from app.api.v1 import omnichannel, omnichannel_webhooks
from app.api.v1 import myagi
from app.api.v1 import statistics
from app.api.v1 import public_stats
from app.api.v1 import portal
from app.api.v1 import portal_mamify
from app.api.v1 import partner
from app.api.v1 import portal_statistics
from app.api.v1 import portal_proposals
from app.api.v1 import campaign_proposals
from app.api.v1 import bundle_social_webhooks

app = FastAPI(
    title=settings.PROJECT_NAME,
    description="Backend services for the Agi Post multi-tenant social publishing platform.",
    version="1.0.0",
    openapi_url=f"{settings.API_V1_STR}/openapi.json",
)

# CORS Configuration
# In production, this must be locked down to the configured frontend origin.
# Wildcards are rejected to preserve authentication cookie/credentials transport.
origins = [
    "http://localhost:3000",
    "http://app.example.com",
    "https://app.46-225-185-149.sslip.io",
    "https://static.149.185.225.46.clients.your-server.de",
    "https://agipostapp.mamify.ai",
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# API V1 Router registration
app.include_router(auth.router, prefix=f"{settings.API_V1_STR}/auth", tags=["auth"])
app.include_router(users.router, prefix=f"{settings.API_V1_STR}/users", tags=["users"])
app.include_router(buffer.router, prefix=f"{settings.API_V1_STR}/buffer", tags=["buffer"])
app.include_router(media.router, prefix=f"{settings.API_V1_STR}/media", tags=["media"])
app.include_router(campaigns.router, prefix=f"{settings.API_V1_STR}/campaigns", tags=["campaigns"])
app.include_router(publications.router, prefix=f"{settings.API_V1_STR}/publications", tags=["publications"])
app.include_router(settings_api.router, prefix=f"{settings.API_V1_STR}/settings", tags=["settings"])
app.include_router(ai.router, prefix=f"{settings.API_V1_STR}/ai", tags=["ai"])
app.include_router(blog_writer_sites.router, prefix=f"{settings.API_V1_STR}/blog-writer/sites", tags=["blog-writer"])
app.include_router(blog_writer_articles.router, prefix=f"{settings.API_V1_STR}/blog-writer/articles", tags=["blog-writer"])
app.include_router(omnichannel.router, prefix=f"{settings.API_V1_STR}/omnichannel-responder", tags=["omnichannel-responder"])
app.include_router(omnichannel_webhooks.router, prefix=f"{settings.API_V1_STR}/omnichannel-responder", tags=["omnichannel-responder"])
app.include_router(myagi.router, prefix=f"{settings.API_V1_STR}/myagi", tags=["myagi"])
app.include_router(statistics.router, prefix=f"{settings.API_V1_STR}/statistics", tags=["statistics"])
# Proposte di campagna scritte dai promoter: qui il lato amministratore
# (elenco/rifiuto). L'approvazione e' la creazione della campagna stessa, vedi
# app/api/v1/campaign_proposals.py.
app.include_router(
    campaign_proposals.router, prefix=f"{settings.API_V1_STR}/campaign-proposals", tags=["campaign-proposals"]
)
app.include_router(public_stats.router, prefix=f"{settings.API_V1_STR}/public/stats", tags=["public"])
# Portale utenti finali: superficie separata da quella admin, ogni query e'
# filtrata sull'utente autenticato (vedi app/api/v1/portal.py).
app.include_router(portal.router, prefix=f"{settings.API_V1_STR}/portal", tags=["portal"])
# Stesso prefisso e stessa dipendenza di autenticazione: e' un file separato solo
# per dimensione (vedi app/api/v1/portal_statistics.py).
app.include_router(
    portal_statistics.router, prefix=f"{settings.API_V1_STR}/portal", tags=["portal"]
)
app.include_router(
    portal_proposals.router, prefix=f"{settings.API_V1_STR}/portal", tags=["portal"]
)
app.include_router(
    portal_mamify.router, prefix=f"{settings.API_V1_STR}/portal/auth/mamify", tags=["portal"]
)
# Da server a server per le altre nostre applicazioni, con chiave propria.
app.include_router(partner.router, prefix=f"{settings.API_V1_STR}/partner", tags=["partner"])
# Webhook in ingresso dal provider: endpoint pubblico, autenticato dalla firma
# HMAC (vedi app/api/v1/bundle_social_webhooks.py).
app.include_router(
    bundle_social_webhooks.router,
    prefix=f"{settings.API_V1_STR}/webhooks",
    tags=["webhooks"],
)

@app.get("/")
def read_root():
    return {
        "status": "online",
        "service": settings.PROJECT_NAME,
        "docs_url": "/docs"
    }
