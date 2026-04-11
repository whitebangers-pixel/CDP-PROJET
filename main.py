"""
WEEK25 — API REST (FastAPI + PostgreSQL Supabase)
Corrigé pour correspondre exactement aux colonnes Supabase réelles
"""

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional
import asyncpg
from datetime import datetime
import random
import string
import os
import traceback

app = FastAPI(title="WEEK25 API", version="3.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ══════════════════════════════════════
#  CONFIG SUPABASE
# ══════════════════════════════════════
DB_HOST     = os.getenv("DB_HOST",     "aws-0-eu-west-1.pooler.supabase.com")
DB_NAME     = os.getenv("DB_NAME",     "postgres")
DB_USER     = os.getenv("DB_USER",     "postgres.jlpmpxmcexaffpqjyxlz")
DB_PASSWORD = os.getenv("DB_PASSWORD", "tekojude2006@")
DB_PORT     = int(os.getenv("DB_PORT", "5432"))
NUMERO_PAIEMENT = "90548682"

pool: asyncpg.Pool = None

@app.on_event("startup")
async def startup():
    global pool
    pool = await asyncpg.create_pool(
        host=DB_HOST, port=DB_PORT, database=DB_NAME,
        user=DB_USER, password=DB_PASSWORD,
        ssl="require", min_size=1, max_size=10, command_timeout=30,
    )
    print("✅ Pool DB créé")

@app.on_event("shutdown")
async def shutdown():
    global pool
    if pool:
        await pool.close()

async def run(sql: str, params=None, fetch=True):
    async with pool.acquire() as conn:
        if fetch:
            rows = await conn.fetch(sql, *(params or []))
            return [dict(r) for r in rows]
        else:
            return await conn.execute(sql, *(params or []))

# ══════════════════════════════════════
#  HELPERS : conversion types Python → JSON
# ══════════════════════════════════════
def serialize(v):
    """Convertit UUID, Decimal, datetime, inet en types JSON-safe."""
    t = type(v).__name__
    if t in ("UUID", "Decimal", "IPv4Address", "IPv6Address", "IPv4Network"):
        return str(v)
    if hasattr(v, "isoformat"):   # date / datetime / time
        return str(v)
    return v

def clean(row: dict) -> dict:
    """Applique serialize() sur toutes les valeurs d'un dict."""
    return {k: serialize(v) for k, v in row.items()}

def fmt(row: dict) -> dict:
    """Formate une ligne participants."""
    if not row:
        return row
    r = clean(row)
    return {
        **r,
        "nom_complet":    f"{r.get('prenom','')} {r.get('nom','')}".strip(),
        "montant":        float(r.get("montant") or 0),
        "utilise":        r.get("utilise") == True or r.get("utilise") == "True",
        "billet_utilise": r.get("utilise") == True or r.get("utilise") == "True",
        "est_interne":    r.get("est_interne") == True or r.get("est_interne") == "True",
        "statut":         r.get("statut") or "pending",
        "created_at":     r.get("inscription_le") or "",
    }

def fmt_evenement(row: dict) -> dict:
    """Formate une ligne evenements."""
    if not row:
        return row
    r = clean(row)
    heure = r.get("heure_debut") or ""
    return {
        **r,
        "id":         r.get("id", ""),
        "date":       r.get("date_evt") or "",
        "time":       heure[:5] if len(heure) >= 5 else heure,
        "title":      r.get("titre", ""),
        "desc":       r.get("description") or "",
        "cat":        r.get("categorie") or "autre",
        "lieu":       r.get("lieu") or "",
        "est_soiree": r.get("est_soiree") == True or r.get("est_soiree") == "True",
    }

async def generer_ticket(type_ticket: str) -> str:
    prefix = "SO" if type_ticket == "soiree" else "SW"
    suffix = "".join(random.choices(string.ascii_uppercase + string.digits, k=8))
    ticket = f"{prefix}2026{suffix}"
    existing = await run("SELECT numero_ticket FROM participants WHERE numero_ticket = $1", [ticket])
    return ticket if not existing else await generer_ticket(type_ticket)

# ══════════════════════════════════════
#  SCHEMAS
# ══════════════════════════════════════
class InscriptionIn(BaseModel):
    nom:              str
    prenom:           str
    telephone:        str
    email:            Optional[str]  = None
    origine:          str
    est_interne:      bool           = True
    type_ticket:      str            = "semaine"
    evenement_id:     Optional[str]  = None
    operateur:        str            = "Mix by Yas (Moov)"
    code_transaction: str
    montant:          float
    soiree_id:        Optional[str]  = None

class StatutUpdate(BaseModel):
    statut: str

class InscriptionUpdate(BaseModel):
    nom:              Optional[str]  = None
    prenom:           Optional[str]  = None
    telephone:        Optional[str]  = None
    email:            Optional[str]  = None
    origine:          Optional[str]  = None
    est_interne:      Optional[bool] = None
    operateur:        Optional[str]  = None
    code_transaction: Optional[str]  = None
    statut:           Optional[str]  = None

class EvenementIn(BaseModel):
    date_evt:    str
    heure_debut: str
    titre:       str
    description: Optional[str] = None
    categorie:   str           = "autre"
    lieu:        Optional[str] = None
    est_soiree:  bool          = False

class TarifsUpdate(BaseModel):
    semaine_interne: Optional[float] = None
    semaine_externe: Optional[float] = None
    soiree_interne:  Optional[float] = None
    soiree_externe:  Optional[float] = None

class CommentaireIn(BaseModel):
    evenement_id: str
    pseudo:       str = "Anonyme"
    contenu:      str

# ══════════════════════════════════════
#  ROOT + HEALTH
# ══════════════════════════════════════
@app.get("/")
def root():
    return {"app": "WEEK25 API", "status": "en ligne", "version": "3.0.0"}

@app.get("/health")
async def health():
    try:
        await run("SELECT 1")
        return {"status": "ok", "db": "connected"}
    except Exception as e:
        raise HTTPException(500, f"DB error: {str(e)}")

# ══════════════════════════════════════
#  DEBUG — erreurs détaillées
# ══════════════════════════════════════
@app.get("/debug/evenements")
async def debug_evenements():
    try:
        rows = await run("SELECT * FROM evenements LIMIT 2")
        return {"success": True, "count": len(rows), "sample": [clean(r) for r in rows]}
    except Exception as e:
        return {"success": False, "error": str(e), "trace": traceback.format_exc()}

@app.get("/debug/participants")
async def debug_participants():
    try:
        rows = await run("SELECT * FROM participants LIMIT 2")
        return {"success": True, "count": len(rows), "sample": [clean(r) for r in rows]}
    except Exception as e:
        return {"success": False, "error": str(e), "trace": traceback.format_exc()}

@app.get("/debug/tarifs")
async def debug_tarifs():
    try:
        rows = await run("SELECT * FROM tarifs LIMIT 10")
        return {"success": True, "rows": [clean(r) for r in rows]}
    except Exception as e:
        return {"success": False, "error": str(e), "trace": traceback.format_exc()}

# ══════════════════════════════════════
#  INSCRIPTIONS
# ══════════════════════════════════════
@app.get("/api/inscriptions")
async def get_inscriptions(
    statut:      Optional[str] = None,
    type_ticket: Optional[str] = None,
    recherche:   Optional[str] = None,
    limit:       int = 500,
):
    try:
        # evenement_id est UUID dans les deux tables — cast direct sans ::text
        sql = """
            SELECT p.*, e.titre AS soiree_titre
            FROM participants p
            LEFT JOIN evenements e ON e.id = p.evenement_id
            WHERE 1=1
        """
        conditions, params = [], []
        i = 1
        if statut:
            conditions.append(f"AND p.statut = ${i}"); params.append(statut); i += 1
        if type_ticket:
            conditions.append(f"AND p.type_ticket = ${i}"); params.append(type_ticket); i += 1
        if recherche:
            q = f"%{recherche}%"
            conditions.append(
                f"AND (p.nom ILIKE ${i} OR p.prenom ILIKE ${i+1} OR p.numero_ticket ILIKE ${i+2})"
            )
            params.extend([q, q, q]); i += 3
        sql += " ".join(conditions) + f" ORDER BY p.inscription_le DESC LIMIT {limit}"
        rows = await run(sql, params)
        return [fmt(r) for r in rows]
    except Exception as e:
        raise HTTPException(500, f"Erreur inscriptions: {str(e)}\n{traceback.format_exc()}")


@app.get("/api/inscriptions/export/csv")
async def export_csv(statut: Optional[str] = None):
    from fastapi.responses import StreamingResponse
    import csv, io
    try:
        sql = "SELECT * FROM participants ORDER BY inscription_le DESC"
        params = []
        if statut:
            sql = "SELECT * FROM participants WHERE statut = $1 ORDER BY inscription_le DESC"
            params = [statut]
        rows = await run(sql, params)
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(["Ticket","Type","Nom","Prénom","École","Origine","Tél","Email",
                         "Montant","Transaction","Opérateur","Statut","Utilisé","Date"])
        for r in rows:
            r2 = clean(r)
            writer.writerow([
                r2.get("numero_ticket",""), r2.get("type_ticket",""),
                r2.get("nom",""), r2.get("prenom",""),
                "Oui" if r2.get("est_interne") else "Non",
                r2.get("origine",""), r2.get("telephone",""), r2.get("email",""),
                r2.get("montant",""), r2.get("code_transaction",""),
                r2.get("operateur",""), r2.get("statut",""),
                "Oui" if r2.get("utilise") else "Non",
                str(r2.get("inscription_le",""))[:10],
            ])
        output.seek(0)
        return StreamingResponse(
            iter(["\ufeff" + output.getvalue()]),
            media_type="text/csv",
            headers={"Content-Disposition":
                f'attachment; filename="inscriptions-week25-{datetime.now().strftime("%Y%m%d")}.csv"'}
        )
    except Exception as e:
        raise HTTPException(500, f"Erreur export CSV: {str(e)}")


@app.get("/api/inscriptions/{numero_ticket}")
async def get_inscription(numero_ticket: str):
    try:
        rows = await run(
            """SELECT p.*, e.titre AS soiree_titre
               FROM participants p
               LEFT JOIN evenements e ON e.id = p.evenement_id
               WHERE p.numero_ticket = $1""",
            [numero_ticket.upper()]
        )
        if not rows:
            raise HTTPException(404, "Ticket introuvable")
        return fmt(rows[0])
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(500, f"Erreur: {str(e)}")


@app.post("/api/inscriptions", status_code=201)
async def creer_inscription(body: InscriptionIn):
    try:
        evt_id = body.evenement_id or body.soiree_id or None
        # Convertir evenement_id string → UUID si fourni
        evt_uuid = None
        if evt_id:
            try:
                import uuid
                evt_uuid = uuid.UUID(evt_id)
            except Exception:
                evt_uuid = None

        ticket = await generer_ticket(body.type_ticket)
        statut_initial = "confirmed" if body.code_transaction == "CASH" else "pending"

        await run(
            """INSERT INTO participants
                (numero_ticket, nom, prenom, telephone, email, origine,
                 est_interne, type_ticket, evenement_id, operateur,
                 code_transaction, montant, statut, utilise)
               VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,FALSE)""",
            [
                ticket,
                body.nom.strip(), body.prenom.strip(),
                body.telephone.strip(), body.email or None,
                body.origine.strip(), body.est_interne,
                body.type_ticket, evt_uuid,
                body.operateur, body.code_transaction.strip(),
                body.montant, statut_initial,
            ],
            fetch=False
        )
        rows = await run("SELECT * FROM participants WHERE numero_ticket = $1", [ticket])
        return fmt(rows[0])
    except Exception as e:
        raise HTTPException(500, f"Erreur création inscription: {str(e)}\n{traceback.format_exc()}")


@app.patch("/api/inscriptions/{numero_ticket}/statut")
async def changer_statut(numero_ticket: str, body: StatutUpdate):
    try:
        if body.statut not in ("pending", "confirmed", "rejected"):
            raise HTTPException(400, "Statut invalide")
        now = datetime.now()
        await run(
            "UPDATE participants SET statut = $1, statut_modifie_le = $2 WHERE numero_ticket = $3",
            [body.statut, now, numero_ticket.upper()],
            fetch=False
        )
        rows = await run("SELECT * FROM participants WHERE numero_ticket = $1", [numero_ticket.upper()])
        if not rows:
            raise HTTPException(404, "Ticket introuvable")
        return fmt(rows[0])
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(500, f"Erreur statut: {str(e)}\n{traceback.format_exc()}")


@app.patch("/api/inscriptions/{numero_ticket}/utiliser")
async def utiliser_ticket(numero_ticket: str):
    try:
        rows = await run("SELECT * FROM participants WHERE numero_ticket = $1", [numero_ticket.upper()])
        if not rows:
            raise HTTPException(404, "Ticket introuvable")
        now = datetime.now()
        await run(
            "UPDATE participants SET utilise = TRUE, utilise_le = $1 WHERE numero_ticket = $2",
            [now, numero_ticket.upper()], fetch=False
        )
        rows = await run("SELECT * FROM participants WHERE numero_ticket = $1", [numero_ticket.upper()])
        return fmt(rows[0])
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(500, f"Erreur utilisation: {str(e)}")


@app.patch("/api/inscriptions/{numero_ticket}")
async def modifier_inscription(numero_ticket: str, body: InscriptionUpdate):
    try:
        # Colonnes autorisées (correspondant exactement à la table)
        col_map = {
            "nom": "nom", "prenom": "prenom", "telephone": "telephone",
            "email": "email", "origine": "origine", "est_interne": "est_interne",
            "operateur": "operateur", "code_transaction": "code_transaction",
            "statut": "statut",
        }
        champs = {col_map[k]: v for k, v in body.model_dump().items()
                  if v is not None and k in col_map}
        if not champs:
            raise HTTPException(400, "Aucun champ à modifier")
        sets = ", ".join(f"{k} = ${i+1}" for i, k in enumerate(champs))
        vals = list(champs.values()) + [numero_ticket.upper()]
        await run(
            f"UPDATE participants SET {sets} WHERE numero_ticket = ${len(vals)}",
            vals, fetch=False
        )
        rows = await run("SELECT * FROM participants WHERE numero_ticket = $1", [numero_ticket.upper()])
        if not rows:
            raise HTTPException(404, "Ticket introuvable")
        return fmt(rows[0])
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(500, f"Erreur modification: {str(e)}")


@app.delete("/api/inscriptions/{numero_ticket}")
async def supprimer_inscription(numero_ticket: str):
    try:
        await run("DELETE FROM participants WHERE numero_ticket = $1",
                  [numero_ticket.upper()], fetch=False)
        return {"success": True}
    except Exception as e:
        raise HTTPException(500, f"Erreur suppression: {str(e)}")

# ══════════════════════════════════════
#  VALIDATION
# ══════════════════════════════════════
@app.get("/api/validation/ticket/{numero_ticket}")
async def verifier_ticket(numero_ticket: str):
    try:
        rows = await run(
            "SELECT * FROM participants WHERE numero_ticket = $1",
            [numero_ticket.upper()]
        )
        if not rows:
            return {"found": False}
        d = clean(rows[0])
        return {
            "found":          True,
            "numero_ticket":  d.get("numero_ticket"),
            "nom_complet":    f"{d.get('prenom','')} {d.get('nom','')}".strip(),
            "type_ticket":    d.get("type_ticket"),
            "statut":         d.get("statut"),
            "utilise":        d.get("utilise") in (True, "True"),
            "montant":        float(d.get("montant") or 0),
            "telephone":      d.get("telephone",""),
            "origine":        d.get("origine",""),
            "est_interne":    d.get("est_interne") in (True, "True"),
        }
    except Exception as e:
        raise HTTPException(500, f"Erreur vérification: {str(e)}")


@app.post("/api/validation/entree")
async def valider_entree(numero_ticket: str):
    try:
        rows = await run("SELECT * FROM participants WHERE numero_ticket = $1", [numero_ticket.upper()])
        if not rows:
            return {"succes": False, "code": "NOT_FOUND", "message": "Ticket introuvable"}
        p = clean(rows[0])
        if p["statut"] == "rejected":
            return {"succes": False, "code": "REJECTED", "message": "Ticket refusé"}
        if p["statut"] == "pending":
            return {"succes": False, "code": "PENDING", "message": "Paiement non confirmé"}
        if p.get("utilise") in (True, "True"):
            return {"succes": False, "code": "ALREADY_USED", "message": "Ticket déjà utilisé"}
        now = datetime.now()
        await run(
            "UPDATE participants SET utilise = TRUE, utilise_le = $1 WHERE numero_ticket = $2",
            [now, numero_ticket.upper()], fetch=False
        )
        return {
            "succes": True, "code": "OK", "message": "Entrée validée",
            "nom":    f"{p.get('prenom','')} {p.get('nom','')}".strip(),
            "ticket": p["numero_ticket"],
            "type":   p["type_ticket"],
            "montant": float(p.get("montant") or 0),
        }
    except Exception as e:
        raise HTTPException(500, f"Erreur validation entrée: {str(e)}")


@app.get("/api/validation/recherche")
async def rechercher_par_nom(q: str):
    try:
        if len(q) < 2:
            raise HTTPException(400, "Tape au moins 2 caractères")
        terme = f"%{q}%"
        rows = await run(
            """SELECT numero_ticket, nom, prenom, statut, type_ticket, utilise
               FROM participants
               WHERE nom ILIKE $1 OR prenom ILIKE $2
               ORDER BY nom LIMIT 20""",
            [terme, terme]
        )
        items = []
        for r in rows:
            rc = clean(r)
            rc["nom_complet"] = f"{rc.get('prenom','')} {rc.get('nom','')}".strip()
            rc["utilise"] = rc.get("utilise") in (True, "True")
            items.append(rc)
        return {"total": len(items), "items": items}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(500, f"Erreur recherche: {str(e)}")

# ══════════════════════════════════════
#  ÉVÉNEMENTS
# ══════════════════════════════════════
@app.get("/api/evenements")
async def get_evenements(date: Optional[str] = None, categorie: Optional[str] = None):
    try:
        sql = "SELECT * FROM evenements WHERE actif = TRUE"
        params, i = [], 1
        if date:
            sql += f" AND date_evt = ${i}"; params.append(date); i += 1
        if categorie:
            sql += f" AND categorie = ${i}"; params.append(categorie); i += 1
        sql += " ORDER BY date_evt, heure_debut"
        rows = await run(sql, params)
        return [fmt_evenement(r) for r in rows]
    except Exception as e:
        raise HTTPException(500, f"Erreur evenements: {str(e)}\n{traceback.format_exc()}")


@app.get("/api/evenements/soirees")
async def get_soirees():
    try:
        rows = await run(
            "SELECT * FROM evenements WHERE actif = TRUE AND est_soiree = TRUE ORDER BY date_evt, heure_debut"
        )
        return [fmt_evenement(r) for r in rows]
    except Exception as e:
        raise HTTPException(500, f"Erreur soirees: {str(e)}")


@app.get("/api/evenements/{evenement_id}")
async def get_evenement(evenement_id: str):
    try:
        import uuid
        try:
            uid = uuid.UUID(evenement_id)
            rows = await run("SELECT * FROM evenements WHERE id = $1", [uid])
        except ValueError:
            rows = []
        if not rows:
            raise HTTPException(404, "Événement introuvable")
        return fmt_evenement(rows[0])
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(500, f"Erreur get_evenement: {str(e)}")


@app.post("/api/evenements", status_code=201)
async def creer_evenement(body: EvenementIn):
    try:
        heure = body.heure_debut + ":00" if len(body.heure_debut) == 5 else body.heure_debut
        est_soiree = body.est_soiree or body.categorie == "soiree"
        await run(
            """INSERT INTO evenements
               (date_evt, heure_debut, titre, description, categorie, lieu, est_soiree, actif)
               VALUES ($1,$2,$3,$4,$5,$6,$7,TRUE)""",
            [body.date_evt, heure, body.titre, body.description,
             body.categorie, body.lieu or "", est_soiree],
            fetch=False
        )
        rows = await run(
            "SELECT * FROM evenements WHERE titre = $1 ORDER BY cree_le DESC LIMIT 1",
            [body.titre]
        )
        return fmt_evenement(rows[0]) if rows else {"success": True}
    except Exception as e:
        raise HTTPException(500, f"Erreur création événement: {str(e)}")


@app.patch("/api/evenements/{evenement_id}")
async def modifier_evenement(evenement_id: str, request: Request):
    try:
        import uuid
        body = await request.json()
        allowed = ["titre","description","lieu","heure_debut","categorie","date_evt","est_soiree","actif"]
        champs = {k: v for k, v in body.items() if k in allowed}
        if not champs:
            return {"success": True}
        sets = ", ".join(f"{k} = ${i+1}" for i, k in enumerate(champs))
        try:
            uid = uuid.UUID(evenement_id)
            vals = list(champs.values()) + [uid]
            await run(f"UPDATE evenements SET {sets} WHERE id = ${len(vals)}", vals, fetch=False)
        except ValueError:
            pass
        return {"success": True}
    except Exception as e:
        raise HTTPException(500, f"Erreur modification événement: {str(e)}")


@app.delete("/api/evenements/{evenement_id}")
async def supprimer_evenement(evenement_id: str):
    try:
        import uuid
        try:
            uid = uuid.UUID(evenement_id)
            await run("UPDATE evenements SET actif = FALSE WHERE id = $1", [uid], fetch=False)
        except ValueError:
            pass
        return {"success": True}
    except Exception as e:
        raise HTTPException(500, f"Erreur suppression événement: {str(e)}")

# ══════════════════════════════════════
#  TARIFS
# ══════════════════════════════════════
@app.get("/api/tarifs")
async def get_tarifs():
    try:
        rows = await run("SELECT type_ticket, profil, montant FROM tarifs WHERE actif = TRUE")
        result = {
            "semaine_interne": 2500, "semaine_externe": 5000,
            "soiree_interne":  1500, "soiree_externe":  3000,
        }
        for r in rows:
            result[f"{r['type_ticket']}_{r['profil']}"] = float(r["montant"])
        return result
    except Exception as e:
        raise HTTPException(500, f"Erreur tarifs: {str(e)}\n{traceback.format_exc()}")


@app.patch("/api/tarifs")
async def update_tarifs(body: TarifsUpdate):
    try:
        mapping = {
            "semaine_interne": ("semaine","interne"),
            "semaine_externe": ("semaine","externe"),
            "soiree_interne":  ("soiree", "interne"),
            "soiree_externe":  ("soiree", "externe"),
        }
        for attr, montant in {k: v for k, v in body.model_dump().items() if v is not None}.items():
            t, p = mapping[attr]
            await run(
                "UPDATE tarifs SET montant = $1 WHERE type_ticket = $2 AND profil = $3",
                [montant, t, p], fetch=False
            )
        return await get_tarifs()
    except Exception as e:
        raise HTTPException(500, f"Erreur update tarifs: {str(e)}")


@app.get("/api/tarifs/ussd")
def get_ussd(montant: float = 2500):
    n = NUMERO_PAIEMENT
    return [
        {"operateur": "Mix by Yas (Moov)", "code": f"*145*1*{int(montant)}*{n}#"},
        {"operateur": "Flooz (Togocel)",    "code": f"*155*1*{int(montant)}*{n}#"},
    ]

# ══════════════════════════════════════
#  COMMENTAIRES
# ══════════════════════════════════════
@app.get("/api/commentaires/{evenement_id}")
async def get_commentaires(evenement_id: str):
    try:
        import uuid
        # evenement_id dans commentaires est TEXT ou UUID selon ta table
        rows = await run(
            "SELECT id, pseudo, contenu, cree_le FROM commentaires WHERE evenement_id::text = $1 AND approuve = TRUE ORDER BY cree_le DESC LIMIT 50",
            [evenement_id]
        )
        return [{"id": str(r["id"]), "pseudo": r["pseudo"], "contenu": r["contenu"], "cree_le": str(r["cree_le"] or "")} for r in rows]
    except Exception as e:
        raise HTTPException(500, f"Erreur commentaires: {str(e)}")


@app.post("/api/commentaires", status_code=201)
async def publier_commentaire(body: CommentaireIn):
    try:
        if not body.contenu.strip():
            raise HTTPException(400, "Commentaire vide")
        await run(
            "INSERT INTO commentaires (evenement_id, pseudo, contenu) VALUES ($1,$2,$3)",
            [body.evenement_id, body.pseudo.strip() or "Anonyme", body.contenu.strip()],
            fetch=False
        )
        return {"success": True}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(500, f"Erreur publication: {str(e)}")

# ══════════════════════════════════════
#  GALERIE
# ══════════════════════════════════════
@app.get("/api/galerie")
async def get_photos():
    try:
        rows = await run(
            "SELECT id, url, legende, cree_le FROM photos WHERE approuve = TRUE ORDER BY cree_le DESC LIMIT 100"
        )
        return [{"id": str(r["id"]), "url": r["url"], "legende": r.get("legende",""), "cree_le": str(r.get("cree_le") or "")} for r in rows]
    except Exception as e:
        raise HTTPException(500, f"Erreur galerie: {str(e)}")

# ══════════════════════════════════════
#  STATISTIQUES
# ══════════════════════════════════════
@app.get("/api/stats/dashboard")
async def get_dashboard():
    try:
        rows = await run("SELECT * FROM v_dashboard")
        if not rows:
            return {"total_inscrits":0,"en_attente":0,"confirmes":0,"refuses":0,"entrees_validees":0,"revenus_confirmes":0,"inscrits_aujourdhui":0}
        d = rows[0]
        return {
            "total_inscrits":      int(d.get("total_inscrits") or 0),
            "en_attente":          int(d.get("en_attente") or 0),
            "confirmes":           int(d.get("confirmes") or 0),
            "refuses":             int(d.get("refuses") or 0),
            "entrees_validees":    int(d.get("entrees_validees") or 0),
            "revenus_confirmes":   float(d.get("revenus_confirmes") or 0),
            "inscrits_aujourdhui": int(d.get("inscrits_aujourdhui") or 0),
        }
    except Exception as e:
        raise HTTPException(500, f"Erreur dashboard: {str(e)}\n{traceback.format_exc()}")


@app.get("/api/stats/operateurs")
async def get_stats_operateurs():
    try:
        rows = await run("SELECT * FROM v_stats_operateurs")
        return [{"operateur": r.get("operateur",""), "nb_inscriptions": int(r.get("nb_inscriptions") or 0), "confirmes": int(r.get("confirmes") or 0), "revenus": float(r.get("revenus") or 0)} for r in rows]
    except Exception as e:
        raise HTTPException(500, f"Erreur stats opérateurs: {str(e)}")


@app.get("/api/stats/par-jour")
async def get_stats_par_jour():
    try:
        rows = await run("SELECT * FROM v_inscriptions_par_jour")
        return [{"jour": str(r.get("jour","")), "total": int(r.get("total") or 0), "confirmes": int(r.get("confirmes") or 0), "revenus": float(r.get("revenus") or 0)} for r in rows]
    except Exception as e:
        raise HTTPException(500, f"Erreur stats par jour: {str(e)}")

# ══════════════════════════════════════
#  ENTRÉE
# ══════════════════════════════════════
if __name__ == "__main__":
    import uvicorn
    uvicorn.run("api:app", host="0.0.0.0", port=8000, reload=True)
