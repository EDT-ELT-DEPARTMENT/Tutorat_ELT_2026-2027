import streamlit as st
import sqlite3
import pandas as pd
from datetime import datetime
from pathlib import Path
import os
import io
import re
import unicodedata
import hashlib
import secrets
import hmac

# --- CONFIGURATION DE LA PAGE ---
st.set_page_config(
    page_title="Plateforme de Tutorat - FGE UDL-SBA", 
    page_icon="🎓", 
    layout="wide"
)

DEPARTEMENTS = ["ELT", "AUTO", "ELN", "TLC"]
# Chemins absolus : la base et les documents sont toujours créés à côté de app_tutorat.py,
# quel que soit le dossier de lancement (localhost ou hébergement en ligne).
BASE_DIR = Path(__file__).resolve().parent
DB_PATH = str(BASE_DIR / "tutorat_fge_v5.db")
DOSSIER_DOCS = str(BASE_DIR / "documents_tutorat")
os.makedirs(DOSSIER_DOCS, exist_ok=True)

# --- INITIALISATION DE LA BASE DE DONNÉES LOCALE (SQLite) ---
def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    
    # 1. Table des Étudiants (Tutorés)
    c.execute('''CREATE TABLE IF NOT EXISTS tutores (
                    matricule TEXT PRIMARY KEY,
                    nom_prenom TEXT NOT NULL,
                    email TEXT,
                    telephone TEXT,
                    promotion TEXT,
                    groupe TEXT,
                    sous_groupe TEXT,
                    departement TEXT
                )''')
                
    # 2. Table des Enseignants
    c.execute('''CREATE TABLE IF NOT EXISTS enseignants (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    nom_prenom TEXT NOT NULL,
                    departement TEXT,
                    est_tuteur INTEGER DEFAULT 0
                )''')
                
    # 3. Table des Matières / Modules
    c.execute('''CREATE TABLE IF NOT EXISTS matieres (
                    code TEXT PRIMARY KEY,
                    intitule TEXT NOT NULL,
                    semestre TEXT,
                    departement TEXT,
                    promotion TEXT
                )''')
                
    # 4. Table de l'Emploi du Temps (dataEDT)
    c.execute('''CREATE TABLE IF NOT EXISTS emploi_du_temps (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    enseignement TEXT,
                    code TEXT,
                    enseignant TEXT,
                    horaire TEXT,
                    jour TEXT,
                    lieu TEXT,
                    promotion TEXT,
                    groupe TEXT,
                    sous_groupe TEXT,
                    departement TEXT
                )''')
                
    # 5. Table des Requêtes
    c.execute('''CREATE TABLE IF NOT EXISTS requetes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    matricule_tutore TEXT,
                    id_enseignant INTEGER,
                    objet TEXT,
                    message_etudiant TEXT,
                    reponse_enseignant TEXT,
                    document_joint TEXT,
                    statut TEXT DEFAULT 'En attente de traitement',
                    date_demande TEXT
                )''')
    # 6. Authentification individuelle des enseignants tuteurs
    c.execute('''CREATE TABLE IF NOT EXISTS authentification_enseignants (
                    id_enseignant INTEGER PRIMARY KEY,
                    mot_de_passe_hash TEXT NOT NULL,
                    date_creation TEXT NOT NULL,
                    date_modification TEXT NOT NULL,
                    FOREIGN KEY (id_enseignant) REFERENCES enseignants(id)
                )''')

    # 7. Demandes de réinitialisation de mot de passe
    c.execute('''CREATE TABLE IF NOT EXISTS demandes_reinitialisation_enseignants (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    id_enseignant INTEGER NOT NULL,
                    statut TEXT DEFAULT 'En attente',
                    date_demande TEXT NOT NULL,
                    date_traitement TEXT,
                    FOREIGN KEY (id_enseignant) REFERENCES enseignants(id)
                )''')

    # 8. Authentification individuelle des étudiants par matricule
    c.execute('''CREATE TABLE IF NOT EXISTS authentification_etudiants (
                    matricule TEXT PRIMARY KEY,
                    mot_de_passe_hash TEXT NOT NULL,
                    date_creation TEXT NOT NULL,
                    date_modification TEXT NOT NULL,
                    FOREIGN KEY (matricule) REFERENCES tutores(matricule)
                )''')

    # 9. Demandes de réinitialisation des mots de passe étudiants
    c.execute('''CREATE TABLE IF NOT EXISTS demandes_reinitialisation_etudiants (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    matricule TEXT NOT NULL,
                    statut TEXT DEFAULT 'En attente',
                    date_demande TEXT NOT NULL,
                    date_traitement TEXT,
                    FOREIGN KEY (matricule) REFERENCES tutores(matricule)
                )''')

    c.execute('''CREATE TABLE IF NOT EXISTS affectations_groupes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    departement TEXT NOT NULL,
                    promotion TEXT NOT NULL,
                    groupe TEXT NOT NULL,
                    id_enseignant INTEGER NOT NULL,
                    date_affectation TEXT NOT NULL,
                    UNIQUE(departement, promotion, groupe, id_enseignant),
                    FOREIGN KEY (id_enseignant) REFERENCES enseignants(id)
                )''')

    # Migration transparente de l'ancien modèle (un seul tuteur par groupe)
    # vers le nouveau modèle (plusieurs tuteurs par groupe).
    infos_indexes = c.execute("PRAGMA index_list(affectations_groupes)").fetchall()
    ancienne_contrainte = False
    for index_info in infos_indexes:
        if int(index_info[2]) == 1:
            nom_index = index_info[1]
            colonnes_index = [
                x[2] for x in c.execute(f'PRAGMA index_info("{nom_index}")').fetchall()
            ]
            if colonnes_index == ["departement", "promotion", "groupe"]:
                ancienne_contrainte = True
                break

    if ancienne_contrainte:
        c.execute("ALTER TABLE affectations_groupes RENAME TO affectations_groupes_ancienne")
        c.execute('''CREATE TABLE affectations_groupes (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        departement TEXT NOT NULL,
                        promotion TEXT NOT NULL,
                        groupe TEXT NOT NULL,
                        id_enseignant INTEGER NOT NULL,
                        date_affectation TEXT NOT NULL,
                        UNIQUE(departement, promotion, groupe, id_enseignant),
                        FOREIGN KEY (id_enseignant) REFERENCES enseignants(id)
                    )''')
        c.execute('''INSERT OR IGNORE INTO affectations_groupes
                     (id, departement, promotion, groupe, id_enseignant, date_affectation)
                     SELECT id, departement, promotion, groupe, id_enseignant, date_affectation
                     FROM affectations_groupes_ancienne''')
        c.execute("DROP TABLE affectations_groupes_ancienne")

    conn.commit()
    conn.close()

init_db()

def get_connection():
    return sqlite3.connect(DB_PATH)


def _tuteurs_du_groupe(departement, promotion, groupe):
    """Retourne tous les enseignants tuteurs affectés au groupe pédagogique."""
    conn = get_connection()
    try:
        return conn.execute(
            """SELECT e.id, e.nom_prenom, e.departement
               FROM affectations_groupes ag
               JOIN enseignants e ON e.id = ag.id_enseignant
               WHERE ag.departement = ? AND ag.promotion = ? AND ag.groupe = ?
                 AND e.est_tuteur = 1
               ORDER BY e.nom_prenom""",
            (departement, promotion, groupe)
        ).fetchall()
    finally:
        conn.close()


def _tuteur_du_groupe(departement, promotion, groupe):
    """Compatibilité avec les anciens appels : retourne le premier tuteur, s'il existe."""
    tuteurs = _tuteurs_du_groupe(departement, promotion, groupe)
    return tuteurs[0] if tuteurs else None


def _hachage_mot_de_passe(mot_de_passe, sel=None):
    """Hachage PBKDF2 : le mot de passe n'est jamais enregistré en clair."""
    if sel is None:
        sel = secrets.token_hex(16)
    derive = hashlib.pbkdf2_hmac(
        "sha256",
        mot_de_passe.encode("utf-8"),
        bytes.fromhex(sel),
        310000
    )
    return f"{sel}${derive.hex()}"


def _verifier_mot_de_passe(mot_de_passe, valeur_stockee):
    try:
        sel, empreinte = valeur_stockee.split("$", 1)
        return hmac.compare_digest(_hachage_mot_de_passe(mot_de_passe, sel), valeur_stockee)
    except Exception:
        return False


def _verifier_mot_de_passe_enseignant(mot_de_passe, valeur_stockee):
    return _verifier_mot_de_passe(mot_de_passe, valeur_stockee)


def _mot_de_passe_enseignant_existe(id_enseignant):
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT mot_de_passe_hash FROM authentification_enseignants WHERE id_enseignant = ?",
            (id_enseignant,)
        ).fetchone()
        return row[0] if row else None
    finally:
        conn.close()


def _enregistrer_mot_de_passe_enseignant(id_enseignant, mot_de_passe):
    maintenant = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = get_connection()
    try:
        conn.execute(
            """INSERT INTO authentification_enseignants
               (id_enseignant, mot_de_passe_hash, date_creation, date_modification)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(id_enseignant) DO UPDATE SET
               mot_de_passe_hash=excluded.mot_de_passe_hash,
               date_modification=excluded.date_modification""",
            (id_enseignant, _hachage_mot_de_passe(mot_de_passe), maintenant, maintenant)
        )
        conn.commit()
    finally:
        conn.close()


def _demander_reinitialisation_enseignant(id_enseignant):
    conn = get_connection()
    try:
        deja = conn.execute(
            """SELECT id FROM demandes_reinitialisation_enseignants
               WHERE id_enseignant = ? AND statut = 'En attente'""",
            (id_enseignant,)
        ).fetchone()
        if deja:
            return False
        conn.execute(
            """INSERT INTO demandes_reinitialisation_enseignants
               (id_enseignant, statut, date_demande)
               VALUES (?, 'En attente', ?)""",
            (id_enseignant, datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        )
        conn.commit()
        return True
    finally:
        conn.close()


def _mot_de_passe_etudiant_existe(matricule):
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT mot_de_passe_hash FROM authentification_etudiants WHERE matricule = ?",
            (matricule,)
        ).fetchone()
        return row[0] if row else None
    finally:
        conn.close()


def _enregistrer_mot_de_passe_etudiant(matricule, mot_de_passe):
    maintenant = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = get_connection()
    try:
        conn.execute(
            """INSERT INTO authentification_etudiants
               (matricule, mot_de_passe_hash, date_creation, date_modification)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(matricule) DO UPDATE SET
               mot_de_passe_hash=excluded.mot_de_passe_hash,
               date_modification=excluded.date_modification""",
            (matricule, _hachage_mot_de_passe(mot_de_passe), maintenant, maintenant)
        )
        conn.commit()
    finally:
        conn.close()


def _demander_reinitialisation_etudiant(matricule):
    conn = get_connection()
    try:
        deja = conn.execute(
            """SELECT id FROM demandes_reinitialisation_etudiants
               WHERE matricule = ? AND statut = 'En attente'""",
            (matricule,)
        ).fetchone()
        if deja:
            return False
        conn.execute(
            """INSERT INTO demandes_reinitialisation_etudiants
               (matricule, statut, date_demande)
               VALUES (?, 'En attente', ?)""",
            (matricule, datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        )
        conn.commit()
        return True
    finally:
        conn.close()


def normaliser_departement(val):
    v = unicodedata.normalize("NFKD", str(val)).encode("ascii", "ignore").decode("ascii").strip().upper()
    if v in DEPARTEMENTS:
        return v
    # ÉLECTRONIQUE doit être testé AVANT ÉLECTROTECHNIQUE : les deux commencent par « ELECTRO ».
    if "ELECTRON" in v or v == "ELN":
        return "ELN"
    elif "ELECTRO" in v or v == "ELT":
        return "ELT"
    elif "AUTO" in v:
        return "AUTO"
    elif "TELECOM" in v or v == "TLC":
        return "TLC"
    return "ELT"

# ==========================================
# OUTILS DE NETTOYAGE ET D'IMPORT (partagés par l'amorçage automatique et l'administration)
# ==========================================
def _txt(valeur):
    """Texte propre : espaces normalisés, NaN / None / 'nan' -> chaîne vide."""
    try:
        if valeur is None or pd.isna(valeur):
            return ""
    except Exception:
        if valeur is None:
            return ""
    t = re.sub(r"\s+", " ", str(valeur).replace("\u00a0", " ")).strip()
    return "" if t.casefold() in {"nan", "none", "nat", "<na>"} else t


def _sans_accents(texte):
    t = unicodedata.normalize("NFKD", str(texte))
    return "".join(ch for ch in t if not unicodedata.combining(ch))


def _cle_nom(texte):
    """Clé de comparaison d'un nom : sans accents, sans casse, mots triés (NOM Prénom = Prénom NOM)."""
    mots = re.findall(r"[a-z0-9]+", _sans_accents(texte).lower())
    return " ".join(sorted(mots))


def _matricule(valeur):
    t = _txt(valeur)
    return t[:-2] if re.fullmatch(r"\d+\.0", t) else t


def _telephone(valeur):
    t = _matricule(valeur)
    return "0" + t if re.fullmatch(r"[5-7]\d{8}", t) else t


def _nettoyer_colonnes(df):
    """Retire les espaces parasites des en-têtes (ex. « Département » avec espace final)."""
    df = df.copy()
    df.columns = [str(c).strip() for c in df.columns]
    return df


def _colonne(df, *alias):
    """Retrouve une colonne malgré accents, casse, espaces ou ponctuation."""
    index = {re.sub(r"[^a-z0-9]+", "", _sans_accents(c).lower()): c for c in df.columns}
    for a in alias:
        cle = re.sub(r"[^a-z0-9]+", "", _sans_accents(a).lower())
        if cle in index:
            return index[cle]
    return None


def _separer_enseignants(cellule):
    """Découpe « A / B », « A + B », « A & B », « A, B » en noms individuels distincts."""
    noms, vus = [], set()
    for morceau in re.split(r"\s*(?:/|\+|&|,|;)\s*", _txt(cellule)):
        nom = _txt(morceau)
        cle = _cle_nom(nom)
        if cle and cle not in vus and cle not in {"non defini", "nd"}:
            vus.add(cle)
            noms.append(nom)
    return noms


def _lire_table(chemin_ou_fichier, nom=None):
    nom = (nom or str(chemin_ou_fichier)).lower()
    if nom.endswith(".csv"):
        return pd.read_csv(chemin_ou_fichier, dtype=str, keep_default_na=False)
    return pd.read_excel(chemin_ou_fichier, dtype=str, keep_default_na=False)


def _compter(table, condition=""):
    conn = get_connection()
    try:
        return int(conn.execute(f"SELECT COUNT(*) FROM {table} {condition}").fetchone()[0])
    finally:
        conn.close()


def importer_etudiants(df_import, remplacer=False):
    """Importe les étudiants. Si remplacer=True, repart d’une base étudiante vide."""
    df_i = _nettoyer_colonnes(df_import)
    c_mat = _colonne(df_i, "Matricule étudiant", "Matricule", "Mat. Etudiant", "Mat Etudiant")
    c_nom = _colonne(df_i, "Nom")
    c_pre = _colonne(df_i, "Prénom", "Prenom")
    if not c_mat or not c_nom:
        raise ValueError("Colonnes obligatoires absentes : « Matricule étudiant » et « Nom ».")
    c_email = _colonne(df_i, "Email personnel", "Email", "E-mail")
    c_tel = _colonne(df_i, "Numéro de téléphone", "Téléphone", "Telephone", "N° de téléphone")
    c_promo = _colonne(df_i, "Promotion")
    c_grp = _colonne(df_i, "Groupe")
    c_sg = _colonne(df_i, "Sous-groupe", "Sous groupe")
    c_dep = _colonne(df_i, "Département", "Departement")

    conn = get_connection()
    c = conn.cursor()
    ajoutes, mis_a_jour, ignores = 0, 0, 0

    # Remplacement intégral des données étudiantes uniquement.
    # Les enseignants, leurs mots de passe, les matières et l'EDT sont conservés.
    # Les demandes, réponses, authentifications étudiantes et affectations de groupes
    # sont effacées car elles sont liées à l'ancienne liste d'étudiants.
    if remplacer:
        c.execute("DELETE FROM requetes")
        c.execute("DELETE FROM demandes_reinitialisation_etudiants")
        c.execute("DELETE FROM authentification_etudiants")
        c.execute("DELETE FROM affectations_groupes")
        c.execute("DELETE FROM tutores")

    for _, row in df_i.iterrows():
        mat = _matricule(row.get(c_mat))
        nom = _txt(row.get(c_nom))
        prenom = _txt(row.get(c_pre)) if c_pre else ""
        if not mat or not nom:
            ignores += 1
            continue
        nom_complet = f"{nom} {prenom}".strip()
        email = _txt(row.get(c_email)) if c_email else ""
        tel = _telephone(row.get(c_tel)) if c_tel else ""
        promo = _txt(row.get(c_promo)) if c_promo else ""
        groupe = _txt(row.get(c_grp)) if c_grp else ""
        sous_groupe = _txt(row.get(c_sg)) if c_sg else ""
        dept = normaliser_departement(row.get(c_dep)) if c_dep else "ELT"

        c.execute("SELECT matricule FROM tutores WHERE matricule = ?", (mat,))
        if c.fetchone():
            c.execute("""UPDATE tutores SET nom_prenom=?, email=?, telephone=?, promotion=?, groupe=?, sous_groupe=?, departement=?
                         WHERE matricule=?""",
                      (nom_complet, email, tel, promo, groupe, sous_groupe, dept, mat))
            mis_a_jour += 1
        else:
            c.execute("""INSERT INTO tutores (matricule, nom_prenom, email, telephone, promotion, groupe, sous_groupe, departement)
                         VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                      (mat, nom_complet, email, tel, promo, groupe, sous_groupe, dept))
            ajoutes += 1
    conn.commit()
    conn.close()
    return ajoutes, mis_a_jour, ignores


def importer_edt(df_edt):
    """Remplace l'emploi du temps et crée les enseignants / matières. Retourne (lignes, enseignants créés)."""
    df_e = _nettoyer_colonnes(df_edt)
    cols = {
        "ens": _colonne(df_e, "Enseignements", "Enseignement", "Matière", "Matiere"),
        "code": _colonne(df_e, "Code"),
        "prof": _colonne(df_e, "Enseignants", "Enseignant"),
        "horaire": _colonne(df_e, "Horaire"),
        "jour": _colonne(df_e, "Jours", "Jour"),
        "lieu": _colonne(df_e, "Lieu", "Salle"),
        "promo": _colonne(df_e, "Promotion"),
    }
    manquantes = [n for n, v in {"Enseignements": cols["ens"], "Code": cols["code"], "Enseignants": cols["prof"],
                                 "Horaire": cols["horaire"], "Jours": cols["jour"], "Lieu": cols["lieu"],
                                 "Promotion": cols["promo"]}.items() if not v]
    if manquantes:
        raise ValueError("Colonnes absentes du fichier EDT : " + ", ".join(manquantes))
    c_grp = _colonne(df_e, "Groupe")
    c_sg = _colonne(df_e, "Sous-groupe", "Sous groupe")
    c_dep = _colonne(df_e, "Département", "Departement")

    conn = get_connection()
    c = conn.cursor()
    c.execute("DELETE FROM emploi_du_temps")
    existants = {}
    for id_e, nom_e, dep_e in c.execute("SELECT id, nom_prenom, departement FROM enseignants").fetchall():
        existants[(dep_e, _cle_nom(nom_e))] = id_e

    lignes, crees = 0, 0
    for _, row in df_e.iterrows():
        ens = _txt(row.get(cols["ens"]))
        code = _txt(row.get(cols["code"]))
        prof = _txt(row.get(cols["prof"]))
        horaire = _txt(row.get(cols["horaire"]))
        jour = _txt(row.get(cols["jour"]))
        lieu = _txt(row.get(cols["lieu"]))
        promo = _txt(row.get(cols["promo"]))
        groupe = _txt(row.get(c_grp)) if c_grp else ""
        s_groupe = _txt(row.get(c_sg)) if c_sg else ""
        dept = normaliser_departement(row.get(c_dep)) if c_dep else "ELT"
        if not ens and not prof:
            continue

        c.execute("""INSERT INTO emploi_du_temps (enseignement, code, enseignant, horaire, jour, lieu, promotion, groupe, sous_groupe, departement)
                     VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                  (ens, code, prof, horaire, jour, lieu, promo, groupe, s_groupe, dept))
        c.execute("INSERT OR IGNORE INTO matieres (code, intitule, semestre, departement, promotion) VALUES (?, ?, ?, ?, ?)",
                  (code, ens, "S1", dept, promo))

        # Une cellule « A / B » contient deux enseignants distincts : on les crée séparément.
        for nom_ens in _separer_enseignants(prof):
            cle = (dept, _cle_nom(nom_ens))
            if cle not in existants:
                c.execute("INSERT INTO enseignants (nom_prenom, departement, est_tuteur) VALUES (?, ?, 0)", (nom_ens, dept))
                existants[cle] = c.lastrowid
                crees += 1
        lignes += 1
    conn.commit()
    conn.close()
    return lignes, crees


def importer_tuteurs(df_tuteurs):
    """Active les enseignants tuteurs de la liste (créés s'ils n'existent pas). Retourne (activés, créés)."""
    df_t = _nettoyer_colonnes(df_tuteurs)
    c_nom = _colonne(df_t, "Nom et Prénom", "Nom Prénom", "Nom prenom", "Enseignant", "Enseignants", "Nom")
    c_dep = _colonne(df_t, "Département", "Departement")
    if not c_nom:
        raise ValueError("Colonne « Nom et Prénom » absente du fichier des tuteurs.")
    conn = get_connection()
    c = conn.cursor()
    actives, crees = 0, 0
    for _, row in df_t.iterrows():
        nom = _txt(row.get(c_nom))
        if not nom:
            continue
        dept = normaliser_departement(row.get(c_dep)) if c_dep else "ELT"
        cle = _cle_nom(nom)
        trouve = None
        for id_e, nom_e in c.execute("SELECT id, nom_prenom FROM enseignants WHERE departement = ?", (dept,)).fetchall():
            if _cle_nom(nom_e) == cle:
                trouve = id_e
                break
        if trouve is not None:
            c.execute("UPDATE enseignants SET est_tuteur = 1 WHERE id = ?", (trouve,))
            actives += 1
        else:
            c.execute("INSERT INTO enseignants (nom_prenom, departement, est_tuteur) VALUES (?, ?, 1)", (nom, dept))
            crees += 1
    conn.commit()
    conn.close()
    return actives, crees


# ==========================================
# AMORÇAGE AUTOMATIQUE DEPUIS LES FICHIERS EXCEL DU DÉPÔT
# (en ligne, la base SQLite est créée vide : on la remplit avec les fichiers déposés
#  à côté de app_tutorat.py)
# ==========================================
def _cle_fichier(nom):
    return re.sub(r"[^a-z0-9]+", "", _sans_accents(nom).lower())


def chercher_fichiers():
    """Repère les trois fichiers sources dans le dossier de l'application. {rôle: Path ou None}."""
    dossiers = []
    for d in (BASE_DIR, BASE_DIR / "data", BASE_DIR / "donnees", Path.cwd()):
        if d.is_dir() and d not in dossiers:
            dossiers.append(d)
    trouves = {"edt": [], "tuteurs": [], "etudiants": []}
    for d in dossiers:
        for p in d.iterdir():
            if not p.is_file() or p.suffix.lower() not in (".xlsx", ".xls", ".csv") or p.name.startswith("~$"):
                continue
            n = _cle_fichier(p.stem)
            if "dataedt" in n or n.startswith("edt"):
                trouves["edt"].append(p)
            elif "tuteur" in n and "tutorat" not in n:
                trouves["tuteurs"].append(p)
            elif "tutorat" in n and ("etudiant" in n or "liste" in n):
                trouves["etudiants"].append(p)
    # Plusieurs versions : la plus récente, puis le nom le plus « grand » (ex. …_1 avant …)
    return {role: (sorted(lst, key=lambda p: (p.stat().st_mtime, p.name))[-1] if lst else None)
            for role, lst in trouves.items()}


def amorcer_depuis_fichiers(forcer=False):
    """Charge les fichiers Excel du dépôt dans la base.

    forcer=False : uniquement pour les tables vides (aucune donnée en ligne n'est écrasée).
    forcer=True  : recharge tous les fichiers trouvés (étudiants et tuteurs en mise à jour,
                   EDT remplacé comme dans l'import administrateur).
    Retourne la liste des messages du rapport."""
    rapport = []
    fichiers = chercher_fichiers()

    def _lire(p):
        return _lire_table(str(p), p.name)

    try:
        if fichiers["edt"] and (forcer or _compter("emploi_du_temps") == 0):
            lignes, crees = importer_edt(_lire(fichiers["edt"]))
            rapport.append(f"✅ EDT chargé depuis « {fichiers['edt'].name} » : {lignes} lignes, {crees} enseignant(s) créé(s).")
        if fichiers["tuteurs"] and (forcer or _compter("enseignants", "WHERE est_tuteur = 1") == 0):
            act, cre = importer_tuteurs(_lire(fichiers["tuteurs"]))
            rapport.append(f"✅ Tuteurs chargés depuis « {fichiers['tuteurs'].name} » : {act + cre} tuteur(s) actif(s).")
        if fichiers["etudiants"] and (forcer or _compter("tutores") == 0):
            aj, mj, ig = importer_etudiants(_lire(fichiers["etudiants"]))
            rapport.append(f"✅ Étudiants chargés depuis « {fichiers['etudiants'].name} » : {aj} ajouté(s), {mj} mis à jour"
                           + (f", {ig} ignoré(s)." if ig else "."))
    except Exception as exc:
        rapport.append(f"❌ Chargement automatique interrompu : {exc}")
    return rapport


# Amorçage : si la base est vide (cas d'un premier démarrage en ligne), on la remplit
# automatiquement avec les fichiers Excel déposés à côté de l'application.
_rapport_amorcage = amorcer_depuis_fichiers()
if _rapport_amorcage:
    st.session_state["rapport_amorcage"] = _rapport_amorcage

# --- MENU LATÉRAL ---
st.sidebar.title("🎓 Tutorat - FGE")
st.sidebar.markdown("**UDL - Sidi Bel Abbès**")
menu = st.sidebar.radio(
    "Navigation",
    ["🏠 Tableau de Bord", "👨‍🎓 Espace Étudiant", "👨‍🏫 Espace Enseignant", "⚙️ Administration"]
)

# ==========================================
# 1. TABLEAU DE BORD
# ==========================================
if menu == "🏠 Tableau de Bord":
    col_logo, col_titre = st.columns([1, 5])
    with col_logo:
        if os.path.exists("logo.PNG"):
            st.image("logo.PNG", width=110)
    with col_titre:
        st.title("📊 Suivi Global du Tutorat Pédagogique")
        st.markdown("Faculté de Génie Électrique - UDL-SBA (Départements : **ELT, AUTO, ELN, TLC**)")
    
    conn = get_connection()
    nb_etudiants = pd.read_sql("SELECT COUNT(*) as n FROM tutores", conn)['n'][0]
    nb_req = pd.read_sql("SELECT COUNT(*) as n FROM requetes", conn)['n'][0]
    
    # Calcul global des tuteurs uniques et par département
    nb_tuteurs_global = pd.read_sql("SELECT COUNT(DISTINCT nom_prenom) as n FROM enseignants WHERE est_tuteur = 1", conn)['n'][0]
    
    details_tuteurs = []
    for d in DEPARTEMENTS:
        cnt = pd.read_sql("SELECT COUNT(*) as n FROM enseignants WHERE est_tuteur = 1 AND departement = ?", conn, params=(d,))['n'][0]
        details_tuteurs.append(f"{d}: {cnt}")
    str_details_tuteurs = " | ".join(details_tuteurs)
    
    conn.close()
    
    col1, col2, col3 = st.columns(3)
    col1.metric("Étudiants inscrits", nb_etudiants)
    with col2:
        st.metric("Enseignants Tuteurs Actifs", nb_tuteurs_global)
        st.caption(f"**Détail :** {str_details_tuteurs}")
    col3.metric("Requêtes / Demandes", nb_req)

    if nb_etudiants == 0 and nb_tuteurs_global == 0:
        st.warning("⚠️ **La base de données est vide.** L'application en ligne utilise sa propre base SQLite, "
                   "créée vide au démarrage : les données de votre ordinateur (localhost) n'y sont pas.")
        _f_detectes = chercher_fichiers()
        st.markdown("**Fichiers sources recherchés à côté de `app_tutorat.py` :**")
        for _role, _libelle in [("etudiants", "Liste des étudiants (nom contenant « TUTORAT »)"),
                                ("tuteurs", "Liste des tuteurs (ex. tuteurs_departement_ELT.xlsx)"),
                                ("edt", "Emploi du temps (ex. dataEDT-ELT-S1-2027.xlsx)")]:
            if _f_detectes[_role]:
                st.markdown(f"- ✅ {_libelle} : `{_f_detectes[_role].name}`")
            else:
                st.markdown(f"- ❌ {_libelle} : **introuvable**")
        st.info("Déposez ces fichiers dans le dépôt GitHub, dans le même dossier que `app_tutorat.py`, puis redémarrez "
                "l'application. Vous pouvez aussi tout importer depuis **⚙️ Administration** (mot de passe requis).")
        if st.button("🔄 Charger maintenant depuis les fichiers du dépôt", key="btn_amorcage_dashboard"):
            st.session_state["rapport_amorcage"] = amorcer_depuis_fichiers()
            st.rerun()

# ==========================================
# 2. ESPACE ÉTUDIANT
# ==========================================
elif menu == "👨‍🎓 Espace Étudiant":
    st.title("👨‍🎓 Espace Étudiant - Gestion & Requêtes Ciblées")
    st.caption("🔒 Accès personnel sécurisé par votre matricule étudiant et un mot de passe.")

    if "etudiant_connecte" not in st.session_state:
        st.session_state["etudiant_connecte"] = False
    if "matricule_etudiant_connecte" not in st.session_state:
        st.session_state["matricule_etudiant_connecte"] = ""

    if not st.session_state["etudiant_connecte"]:
        st.subheader("🔐 Connexion à votre espace étudiant")
        matricule_auth = st.text_input("Matricule étudiant", key="auth_matricule_etu").strip()
        motdepasse_auth = st.text_input("Mot de passe", type="password", key="auth_mdp_etu")

        etudiant_auth = None
        if matricule_auth:
            conn_auth = get_connection()
            ligne_auth = conn_auth.execute(
                "SELECT matricule, nom_prenom, promotion, departement FROM tutores WHERE matricule = ?",
                (matricule_auth,)
            ).fetchone()
            conn_auth.close()
            if ligne_auth:
                etudiant_auth = ligne_auth

        if etudiant_auth:
            st.info(f"Étudiant reconnu : **{etudiant_auth[1]}** — {etudiant_auth[2]} ({etudiant_auth[3]})")
            hash_etu = _mot_de_passe_etudiant_existe(matricule_auth)
            if not hash_etu:
                st.warning("Première connexion : choisissez un mot de passe personnel (au moins 6 caractères).")
                nouveau_mdp = st.text_input("Créer un mot de passe", type="password", key="creation_mdp_etu")
                confirmer_mdp = st.text_input("Confirmer le mot de passe", type="password", key="confirmation_mdp_etu")
                if st.button("🔐 Créer mon mot de passe et accéder à mon espace", key="creer_mdp_etu"):
                    if len(nouveau_mdp) < 6:
                        st.error("Le mot de passe doit contenir au moins 6 caractères.")
                    elif nouveau_mdp != confirmer_mdp:
                        st.error("Les deux mots de passe ne correspondent pas.")
                    else:
                        _enregistrer_mot_de_passe_etudiant(matricule_auth, nouveau_mdp)
                        st.session_state["etudiant_connecte"] = True
                        st.session_state["matricule_etudiant_connecte"] = matricule_auth
                        st.success("Mot de passe créé. Connexion réussie.")
                        st.rerun()
            else:
                if st.button("➡️ Se connecter", key="connexion_etu"):
                    if _verifier_mot_de_passe(motdepasse_auth, hash_etu):
                        st.session_state["etudiant_connecte"] = True
                        st.session_state["matricule_etudiant_connecte"] = matricule_auth
                        st.rerun()
                    else:
                        st.error("Mot de passe incorrect.")
                st.markdown("---")
                with st.expander("🔑 Mot de passe oublié ?"):
                    st.write("Envoyez une demande. L'administrateur vérifiera votre identité avant d'autoriser la réinitialisation.")
                    if st.button("📨 Demander la réinitialisation", key="demande_reset_etu"):
                        if _demander_reinitialisation_etudiant(matricule_auth):
                            st.success("Demande envoyée à l'administration.")
                        else:
                            st.info("Une demande est déjà en attente pour ce matricule.")
        elif matricule_auth:
            st.error("Matricule introuvable dans la liste officielle des étudiants. Contactez l'administration pour vérifier votre inscription.")
        st.stop()

    # Vérification de la session et récupération de l'identité à chaque affichage
    matricule_session = st.session_state.get("matricule_etudiant_connecte", "")
    conn_session = get_connection()
    profil_session = conn_session.execute(
        "SELECT nom_prenom, promotion, departement FROM tutores WHERE matricule = ?",
        (matricule_session,)
    ).fetchone()
    conn_session.close()
    if not profil_session or not _mot_de_passe_etudiant_existe(matricule_session):
        st.session_state["etudiant_connecte"] = False
        st.session_state["matricule_etudiant_connecte"] = ""
        st.warning("Votre session a expiré. Veuillez vous reconnecter.")
        st.stop()

    col_identite, col_deconnexion = st.columns([5, 1])
    with col_identite:
        st.success(f"Connecté : **{profil_session[0]}** | Matricule : **{matricule_session}** | Promotion : **{profil_session[1]}**")
    with col_deconnexion:
        if st.button("🚪 Déconnexion", key="deconnexion_etu"):
            st.session_state["etudiant_connecte"] = False
            st.session_state["matricule_etudiant_connecte"] = ""
            st.rerun()

        tab1, tab2 = st.tabs(["📝 Mon Profil (Auto-complétion)", "💬 Demande de Soutien & Téléchargement"])
    
        with tab1:
            st.subheader("Identification par Matricule")
            st.info("Votre profil est automatiquement rattaché au matricule utilisé pour votre connexion sécurisée.")
            matricule_input = matricule_session

            conn = get_connection()
            df_etu = pd.read_sql("SELECT * FROM tutores WHERE matricule = ?", conn, params=(matricule_input,))
            conn.close()
            etudiant_trouve = df_etu.iloc[0] if not df_etu.empty else None
            if etudiant_trouve is not None:
                st.success(f"✅ Étudiant reconnu : **{etudiant_trouve['nom_prenom']}** | Promo: **{etudiant_trouve['promotion']}** | Groupe: **{etudiant_trouve['groupe']}** | S-Grp: **{etudiant_trouve['sous_groupe']}**")
            else:
                st.error("Votre fiche étudiant n'est plus présente dans la liste officielle. Contactez l'administration.")

            def_nom = etudiant_trouve['nom_prenom'] if etudiant_trouve is not None else ""
            def_email = etudiant_trouve['email'] if etudiant_trouve is not None else ""
            def_tel = etudiant_trouve['telephone'] if etudiant_trouve is not None else ""
            def_promo = etudiant_trouve['promotion'] if etudiant_trouve is not None else ""
            def_grp = etudiant_trouve['groupe'] if etudiant_trouve is not None else ""
            def_sgrp = etudiant_trouve['sous_groupe'] if etudiant_trouve is not None else ""
            def_dept = etudiant_trouve['departement'] if (etudiant_trouve is not None and etudiant_trouve['departement'] in DEPARTEMENTS) else "ELT"
            idx_dept = DEPARTEMENTS.index(def_dept)

            with st.form("form_profil_etu"):
                st.text_input("Nom et Prénom", value=def_nom, disabled=True)
                col_d, col_p = st.columns(2)
                with col_d:
                    st.text_input("Département", value=def_dept, disabled=True)
                with col_p:
                    st.text_input("Promotion", value=def_promo, disabled=True)

                col_g, col_sg = st.columns(2)
                with col_g:
                    st.text_input("Groupe", value=def_grp, disabled=True)
                with col_sg:
                    st.text_input("Sous-groupe", value=def_sgrp, disabled=True)

                col_e, col_t = st.columns(2)
                with col_e:
                    email = st.text_input("Email personnel", value=def_email)
                with col_t:
                    tel = st.text_input("N° de Téléphone", value=def_tel)

                if st.form_submit_button("Mettre à jour mes coordonnées"):
                    conn = get_connection()
                    conn.execute(
                        "UPDATE tutores SET email = ?, telephone = ? WHERE matricule = ?",
                        (email, tel, matricule_input)
                    )
                    conn.commit()
                    conn.close()
                    st.success("Coordonnées mises à jour. Le groupe et la promotion restent ceux du fichier officiel.")

        with tab2:
            st.subheader("💬 Envoyer une requête et récupérer les réponses / documents")
            mat_req = matricule_session
            st.caption(f"Matricule connecté : **{mat_req}**")
        
            conn = get_connection()
            etu_req = None
            if mat_req:
                df_r = pd.read_sql("SELECT * FROM tutores WHERE matricule = ?", conn, params=(mat_req,))
                if not df_r.empty:
                    etu_req = df_r.iloc[0]
                    st.info(f"👤 Étudiant : **{etu_req['nom_prenom']}** | Dept: **{etu_req['departement']}** | Promo: **{etu_req['promotion']}** | G: **{etu_req['groupe']}** | SG: **{etu_req['sous_groupe']}**")
                else:
                    st.warning("⚠️ Matricule inconnu. Veuillez d'abord remplir votre profil dans l'onglet précédent.")

            if etu_req is not None:
                tuteurs_affectes = _tuteurs_du_groupe(
                    etu_req['departement'], etu_req['promotion'], etu_req['groupe']
                )
                matieres_df = pd.read_sql("""
                    SELECT DISTINCT code, enseignement, enseignant 
                    FROM emploi_du_temps 
                    WHERE departement = ? AND promotion LIKE ?
                """, conn, params=(etu_req['departement'], f"%{etu_req['promotion']}%"))
                conn.close()

                with st.form("form_nouvelle_requete"):
                    if not matieres_df.empty:
                        options_mat = matieres_df['code'] + " - " + matieres_df['enseignement'] + " (Enseignant : " + matieres_df['enseignant'] + ")"
                        choix_matiere = st.selectbox("Matière concernée", options_mat)
                    else:
                        choix_matiere = st.text_input("Intitulé de la matière / sujet :")
                
                    if tuteurs_affectes:
                        st.success("👨‍🏫 Plusieurs enseignants tuteurs sont affectés à votre groupe.")
                        options_tuteurs = {
                            f"{t[1]} ({t[2]}) — ID {t[0]}": int(t[0])
                            for t in tuteurs_affectes
                        }
                        choix_tuteur_libelle = st.selectbox(
                            "Choisissez le tuteur auquel adresser votre demande",
                            options=list(options_tuteurs.keys()),
                            key=f"choix_tuteur_etudiant_{mat_req}"
                        )
                        choix_ens = str(options_tuteurs[choix_tuteur_libelle])
                    else:
                        st.error(
                            "Aucun enseignant tuteur n'est encore affecté à votre groupe "
                            f"({etu_req['departement']} – {etu_req['promotion']} – {etu_req['groupe']}). "
                            "Veuillez contacter l'administration."
                        )
                        choix_ens = None

                    objet = st.text_input("Objet de la demande (ex: Demande de document, correction TD...)")
                    message = st.text_area("Votre message / description détaillée")
                
                    if st.form_submit_button("Envoyer la requête en privé"):
                        if objet and message and choix_ens:
                            id_e = int(choix_ens)
                            date_str = datetime.now().strftime("%Y-%m-%d %H:%M")
                        
                            conn = get_connection()
                            c = conn.cursor()
                            # Statut initial explicite : En attente de traitement
                            c.execute("""INSERT INTO requetes (matricule_tutore, id_enseignant, objet, message_etudiant, reponse_enseignant, document_joint, statut, date_demande)
                                         VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                                  (mat_req, id_e, f"[{choix_matiere.split(' - ')[0]}] {objet}", message, "Aucune réponse pour le moment.", "", "En attente de traitement", date_str))
                            conn.commit()
                            conn.close()
                            st.success("✅ Requête envoyée avec succès ! Elle est actuellement en attente de traitement par votre tuteur.")
                        else:
                            st.warning("Veuillez remplir tous les champs obligatoires.")

                st.markdown("---")
                st.subheader("📋 Suivi de mes requêtes, réponses et téléchargements")
                conn = get_connection()
                mes_req = pd.read_sql("""
                    SELECT r.id, e.nom_prenom AS Enseignant_Tuteur, r.objet AS Objet, r.message_etudiant AS Ma_Demande, 
                           r.reponse_enseignant AS Reponse_Prof, r.document_joint AS Doc_Joint, r.statut AS Statut, r.date_demande AS Date
                    FROM requetes r
                    JOIN enseignants e ON r.id_enseignant = e.id
                    WHERE r.matricule_tutore = ?
                    ORDER BY r.id DESC
                """, conn, params=(mat_req,))
                conn.close()

                if mes_req.empty:
                    st.info("Vous n'avez envoyé aucune requête pour le moment.")
                else:
                    for _, row in mes_req.iterrows():
                        icone_statut = "✅" if row['Statut'] == "Traitée" else "⏳"
                        with st.expander(f"{icone_statut} Requête #{row['id']} - {row['Objet']} [{row['Statut']}]"):
                            st.write(f"📅 **Date :** {row['Date']} | 👨‍🏫 **Tuteur :** {row['Enseignant_Tuteur']}")
                            st.write(f"💬 **Ma demande :** {row['Ma_Demande']}")
                            st.markdown("---")
                            st.write(f"✍️ **Réponse de l'enseignant :** {row['Reponse_Prof']}")
                        
                            contenu_export = f"REQUETE TUTORAT #{row['id']}\nDate: {row['Date']}\nEnseignant: {row['Enseignant_Tuteur']}\nStatut: {row['Statut']}\nObjet: {row['Objet']}\n\nDEMANDE:\n{row['Ma_Demande']}\n\nREPONSE:\n{row['Reponse_Prof']}"
                            st.download_button(
                                label=f"📥 Télécharger le résumé de la réponse (Requête #{row['id']})",
                                data=contenu_export,
                                file_name=f"reponse_requete_{row['id']}.txt",
                                mime="text/plain",
                                key=f"dl_req_{row['id']}"
                            )
                        
                            if row['Doc_Joint'] and os.path.exists(row['Doc_Joint']):
                                nom_fichier = os.path.basename(row['Doc_Joint'])
                                with open(row['Doc_Joint'], "rb") as f:
                                    bytes_file = f.read()
                                st.download_button(
                                    label=f"📎 Télécharger le document joint par le prof : {nom_fichier}",
                                    data=bytes_file,
                                    file_name=nom_fichier,
                                    key=f"dl_doc_{row['id']}"
                                )
            else:
                conn.close()

# ==========================================
# 3. ESPACE ENSEIGNANT
# ==========================================
elif menu == "👨‍🏫 Espace Enseignant":
    st.title("👨‍🏫 Espace Enseignant - Gestion des Tâches & Requêtes")
    st.caption("🔒 Chaque enseignant tuteur accède à ses propres requêtes avec un mot de passe personnel.")

    conn = get_connection()
    filtre_dept_prof = st.selectbox("Filtrer par Département", ["Tous"] + DEPARTEMENTS)
    if filtre_dept_prof == "Tous":
        ens_df = pd.read_sql(
            "SELECT id, nom_prenom, departement FROM enseignants WHERE est_tuteur = 1 ORDER BY nom_prenom",
            conn
        )
    else:
        ens_df = pd.read_sql(
            "SELECT id, nom_prenom, departement FROM enseignants WHERE est_tuteur = 1 AND departement = ? ORDER BY nom_prenom",
            conn,
            params=(filtre_dept_prof,)
        )
    conn.close()

    if ens_df.empty:
        st.info("⚠️ Aucun Enseignant Tuteur actif trouvé.")
    else:
        choix_prof = st.selectbox(
            "Sélectionnez votre nom (Enseignant Tuteur)",
            ens_df['id'].astype(str) + " - " + ens_df['nom_prenom'] + " (" + ens_df['departement'] + ")"
        )
        id_prof = int(choix_prof.split(" - ")[0])
        nom_prof_selectionne = choix_prof.split(" - ")[1].split(" (")[0]
        hash_existant = _mot_de_passe_enseignant_existe(id_prof)
        cle_session = f"enseignant_auth_{id_prof}"

        if not st.session_state.get(cle_session, False):
            st.markdown("---")
            if hash_existant is None:
                st.subheader("🔐 Première connexion — créer votre mot de passe")
                st.info("Choisissez un mot de passe personnel. Il vous sera demandé à chaque accès à votre espace enseignant.")
                with st.form(f"form_creation_mdp_enseignant_{id_prof}"):
                    nouveau_mdp = st.text_input("Créer un mot de passe (6 caractères minimum)", type="password")
                    confirmer_mdp = st.text_input("Confirmer le mot de passe", type="password")
                    valider_creation = st.form_submit_button("Enregistrer mon mot de passe")
                if valider_creation:
                    if len(nouveau_mdp) < 6:
                        st.error("Le mot de passe doit contenir au moins 6 caractères.")
                    elif nouveau_mdp != confirmer_mdp:
                        st.error("Les deux mots de passe ne correspondent pas.")
                    else:
                        _enregistrer_mot_de_passe_enseignant(id_prof, nouveau_mdp)
                        st.session_state[cle_session] = True
                        st.success("Mot de passe créé. Votre espace enseignant est maintenant accessible.")
                        st.rerun()
            else:
                st.subheader("🔐 Accès sécurisé à votre espace")
                with st.form(f"form_connexion_enseignant_{id_prof}"):
                    mdp_saisi = st.text_input("Votre mot de passe", type="password")
                    valider_connexion = st.form_submit_button("Se connecter")
                if valider_connexion:
                    if _verifier_mot_de_passe_enseignant(mdp_saisi, hash_existant):
                        st.session_state[cle_session] = True
                        st.rerun()
                    else:
                        st.error("Mot de passe incorrect.")

                with st.expander("🔑 Mot de passe oublié ?"):
                    st.warning(
                        "Envoyez une demande de réinitialisation. L'administration vérifiera votre identité "
                        "et autorisera la création d'un nouveau mot de passe."
                    )
                    if st.button("Demander la réinitialisation", key=f"btn_reset_enseignant_{id_prof}"):
                        if _demander_reinitialisation_enseignant(id_prof):
                            st.success("Demande envoyée à l'administration. Vous pourrez créer un nouveau mot de passe après validation.")
                        else:
                            st.info("Une demande de réinitialisation est déjà en attente pour ce compte.")
            st.stop()
        else:
            st.success(f"✅ Connecté : **{nom_prof_selectionne}**")
            col_deconnexion, _ = st.columns([1, 5])
            with col_deconnexion:
                if st.button("🔒 Se déconnecter", key=f"logout_enseignant_{id_prof}"):
                    st.session_state[cle_session] = False
                    st.rerun()

        conn = get_connection()
        query = """
            SELECT r.id AS ID, 
                   r.statut AS Statut,
                   r.date_demande AS Date_Demande,
                   t.matricule AS Matricule, 
                   t.nom_prenom AS Etudiant, 
                   t.departement AS Dept,
                   t.promotion AS Promo, 
                   t.groupe AS Groupe, 
                   t.sous_groupe AS Sous_Groupe, 
                   t.email AS Email_Etudiant,
                   t.telephone AS Tel_Etudiant,
                   r.objet AS Objet, 
                   r.message_etudiant AS Demande_Etudiant, 
                   r.reponse_enseignant AS Ma_Reponse, 
                   r.document_joint AS Document_Joint
            FROM requetes r
            JOIN tutores t ON r.matricule_tutore = t.matricule
            WHERE r.id_enseignant = ?
              AND EXISTS (
                SELECT 1 FROM affectations_groupes ag
                WHERE ag.id_enseignant = ?
                  AND ag.departement = t.departement
                  AND ag.promotion = t.promotion
                  AND ag.groupe = t.groupe
            )
            ORDER BY r.id DESC
        """
        mes_requetes_prof = pd.read_sql(query, conn, params=(id_prof, id_prof))
        mes_groupes_df = pd.read_sql("""
            SELECT t.matricule AS Matricule, t.nom_prenom AS Etudiant,
                   t.departement AS Département, t.promotion AS Promotion,
                   t.groupe AS Groupe, t.sous_groupe AS Sous_groupe
            FROM tutores t
            JOIN affectations_groupes ag
              ON ag.departement = t.departement
             AND ag.promotion = t.promotion
             AND ag.groupe = t.groupe
            WHERE ag.id_enseignant = ?
            ORDER BY t.promotion, t.groupe, t.nom_prenom
        """, conn, params=(id_prof,))
        conn.close()

        st.markdown("### 👥 Mes étudiants tutorés")
        st.metric("Étudiants dans mes groupes", len(mes_groupes_df))
        if mes_groupes_df.empty:
            st.info("Aucun groupe ne vous est encore affecté par l'administration.")
        else:
            st.dataframe(mes_groupes_df, use_container_width=True, hide_index=True)
        st.markdown("---")

        if mes_requetes_prof.empty:
            st.info("Vous n'avez aucune tâche ou requête assignée pour le moment.")
        else:
            # 1. Notifications & Compteurs de statut en temps réel
            total_taches = len(mes_requetes_prof)
            en_attente_df = mes_requetes_prof[mes_requetes_prof['Statut'] != 'Traitée']
            traitees_df = mes_requetes_prof[mes_requetes_prof['Statut'] == 'Traitée']
            
            nb_attente = len(en_attente_df)
            nb_traitees = len(traitees_df)
            
            if nb_attente > 0:
                st.warning(f"🔔 **Notification :** Vous avez **{nb_attente} requête(s) en attente de traitement** sur un total de {total_taches} demande(s).")
            else:
                st.success(f"🎉 **Notification :** Toutes vos requêtes ({nb_traitees}/{total_taches}) ont été traitées !")
            
            col_m1, col_m2, col_m3 = st.columns(3)
            col_m1.metric("Total des requêtes reçues", total_taches)
            col_m2.metric("⏳ En attente / Non traitées", nb_attente)
            col_m3.metric("✅ Requêtes Traitées", nb_traitees)
            
            # 2. Bouton de téléchargement Excel de toutes les tâches de l'enseignant
            output_prof = io.BytesIO()
            with pd.ExcelWriter(output_prof, engine='openpyxl') as writer:
                mes_requetes_prof.to_excel(writer, index=False, sheet_name='Mes_Taches_Tutorat')
            excel_prof_data = output_prof.getvalue()
            
            st.download_button(
                label=f"📥 Télécharger la liste complète de mes tâches en Excel ({nom_prof_selectionne})",
                data=excel_prof_data,
                file_name=f"taches_tutorat_{nom_prof_selectionne.replace(' ', '_')}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            )
            
            st.markdown("---")
            
            # 3. Affichage filtré par statut
            vue_filtre = st.radio(
                "Afficher les requêtes :", 
                ["Toutes mes requêtes", "⏳ En attente de traitement uniquement", "✅ Traitées uniquement"],
                horizontal=True
            )
            
            if vue_filtre == "⏳ En attente de traitement uniquement":
                df_affiche = en_attente_df
            elif vue_filtre == "✅ Traitées uniquement":
                df_affiche = traitees_df
            else:
                df_affiche = mes_requetes_prof
                
            if df_affiche.empty:
                st.info("Aucune requête dans cette catégorie.")
            else:
                st.dataframe(df_affiche, use_container_width=True)
            
            # 4. Formulaire de traitement et de réponse
            st.markdown("---")
            st.subheader("✍️ Traiter une requête et mettre à jour son statut")
            with st.form("form_repondre_requete"):
                id_req = st.selectbox(
                    "Sélectionnez l'ID de la requête à traiter", 
                    options=mes_requetes_prof['ID'].tolist(),
                    format_func=lambda x: f"Requête #{x} - {mes_requetes_prof[mes_requetes_prof['ID']==x]['Etudiant'].values[0]} ({mes_requetes_prof[mes_requetes_prof['ID']==x]['Statut'].values[0]})"
                )
                
                # Pré-remplir la réponse existante si la requête a déjà été modifiée
                rep_existante = mes_requetes_prof[mes_requetes_prof['ID'] == id_req]['Ma_Reponse'].values[0]
                if rep_existante == "Aucune réponse pour le moment.":
                    rep_existante = ""
                    
                reponse_texte = st.text_area("Votre réponse / texte explicatif", value=rep_existante)
                statut_choix = st.selectbox("Définir le nouveau statut", ["Traitée", "En attente de traitement"])
                
                uploaded_doc = st.file_uploader("Joindre un document demandé par l'étudiant (PDF, Word, Excel, etc.)", type=["pdf", "docx", "xlsx", "txt", "zip"])
                
                if st.form_submit_button("Enregistrer la réponse et mettre à jour le statut"):
                    conn = get_connection()
                    c = conn.cursor()
                    
                    if uploaded_doc is not None:
                        chemin_doc_sauvegarde = os.path.join(DOSSIER_DOCS, f"req_{id_req}_{uploaded_doc.name}")
                        with open(chemin_doc_sauvegarde, "wb") as f:
                            f.write(uploaded_doc.getbuffer())
                        
                        c.execute("""UPDATE requetes
                                     SET reponse_enseignant = ?, document_joint = ?, statut = ?
                                     WHERE id = ? AND id_enseignant = ?
                                       AND matricule_tutore IN (
                                           SELECT t.matricule FROM tutores t
                                           JOIN affectations_groupes ag
                                             ON ag.departement = t.departement
                                            AND ag.promotion = t.promotion
                                            AND ag.groupe = t.groupe
                                           WHERE ag.id_enseignant = ?
                                       )""",
                                  (reponse_texte, chemin_doc_sauvegarde, statut_choix, id_req, id_prof, id_prof))
                    else:
                        c.execute("""UPDATE requetes
                                     SET reponse_enseignant = ?, statut = ?
                                     WHERE id = ? AND id_enseignant = ?
                                       AND matricule_tutore IN (
                                           SELECT t.matricule FROM tutores t
                                           JOIN affectations_groupes ag
                                             ON ag.departement = t.departement
                                            AND ag.promotion = t.promotion
                                            AND ag.groupe = t.groupe
                                           WHERE ag.id_enseignant = ?
                                       )""",
                                  (reponse_texte, statut_choix, id_req, id_prof, id_prof))
                                  
                    conn.commit()
                    conn.close()
                    st.success(f"✅ Requête #{id_req} mise à jour avec le statut : **{statut_choix}** !")
                    st.rerun()

# ==========================================
# 4. ESPACE ADMINISTRATION
# ==========================================
elif menu == "⚙️ Administration":
    st.title("⚙️ Administration de la Plateforme")
    
    try:
        ADMIN_PASSWORD = str(st.secrets.get("ADMIN_PASSWORD", "admin"))
    except Exception:
        ADMIN_PASSWORD = "admin"
    password_input = st.text_input("Mot de passe administrateur", type="password")
    
    if password_input != ADMIN_PASSWORD:
        if password_input != "":
            st.error("❌ Mot de passe incorrect.")
        st.info("🔒 Saisissez le mot de passe administrateur.")
    else:
        st.success("✅ Accès administrateur autorisé.")
        
        # La répartition des groupes est placée en PREMIER pour être immédiatement visible.
        tab_groupes, tab1, tab2, tab3, tab4, tab5, tab6, tab7, tab8 = st.tabs([
            "🧩 Répartition des groupes",
            "📥 Import Étudiants",
            "📅 Importer EDT & Enseignants",
            "👥 Activer les Tuteurs",
            "📊 Historique & Stats",
            "📋 Supervision Globale",
            "💾 Sauvegarde & Restauration",
            "🔐 Réinitialisation enseignants",
            "🎓 Réinitialisation étudiants"
        ])
        
        with tab1:
            st.subheader("Importer la liste des étudiants")
            uploaded_file = st.file_uploader("Fichier Excel étudiants", type=["csv", "xlsx"], key="up_etu")
            st.warning(
                "Pour repartir exactement de la liste officielle, le remplacement intégral efface "
                "les anciennes fiches étudiants, leurs mots de passe, leurs demandes/réponses et "
                "les affectations de groupes. Les comptes enseignants, leurs mots de passe, "
                "les matières et l'emploi du temps sont conservés."
            )
            if uploaded_file is not None:
                try:
                    df_import = _lire_table(uploaded_file, uploaded_file.name)
                    st.write("Aperçu :", df_import.head())
                    st.caption(f"Nombre de lignes dans le fichier : {len(df_import)}")
                    confirmer_remplacement = st.checkbox(
                        "Je confirme la suppression des anciennes données étudiantes et de leurs demandes.",
                        key="confirmer_remplacement_etudiants"
                    )
                    if st.button(
                        "🧹 Effacer les anciennes données étudiantes et importer cette liste",
                        disabled=not confirmer_remplacement
                    ):
                        importes, mis_a_jour, ignores = importer_etudiants(
                            df_import, remplacer=True
                        )
                        total_apres = _compter("tutores")
                        st.success(
                            f"Remplacement terminé : {total_apres} étudiant(s) dans la base "
                            f"({importes} ajouté(s), {mis_a_jour} mis à jour, {ignores} ignoré(s))."
                        )
                        if total_apres != 126:
                            st.warning(
                                f"Le fichier a produit {total_apres} étudiants au lieu des 126 attendus. "
                                "Vérifie les lignes sans matricule ou sans nom dans le fichier source."
                            )
                        st.info(
                            "Les anciennes affectations de groupes ont été effacées. "
                            "Réaffecte les enseignants dans l'onglet « 🧩 Répartition des groupes »."
                        )
                        st.rerun()
                except Exception as e:
                    st.error(f"Erreur : {e}")

        with tab2:
            st.subheader("Importer le fichier Emploi du Temps (`dataEDT-ELT-S1-2027.xlsx`)")
            edt_file = st.file_uploader("Choisir le fichier dataEDT", type=["xlsx", "csv"], key="up_edt")
            if edt_file is not None:
                try:
                    df_edt = _lire_table(edt_file, edt_file.name)
                    st.write("Aperçu du fichier EDT :", df_edt.head())
                    
                    if st.button("Importer l'EDT et extraire les enseignants/matières"):
                        count, nb_ens_crees = importer_edt(df_edt)
                        st.success(f"✅ Emploi du temps importé ({count} lignes, {nb_ens_crees} enseignant(s) ajouté(s)) !")
                except Exception as e:
                    st.error(f"Erreur : {e}")

        with tab3:
            st.subheader("👥 Sélection progressive et Export Excel des Enseignants Tuteurs")
            with st.expander("📥 Importer une liste de tuteurs (fichier Excel « Nom et Prénom » / « Département »)"):
                fichier_tuteurs = st.file_uploader("Fichier des tuteurs", type=["xlsx", "csv"], key="up_tuteurs")
                if fichier_tuteurs is not None:
                    try:
                        df_tut_import = _lire_table(fichier_tuteurs, fichier_tuteurs.name)
                        st.write("Aperçu :", df_tut_import.head())
                        if st.button("Activer ces enseignants comme tuteurs", key="btn_import_tuteurs"):
                            nb_act, nb_cre = importer_tuteurs(df_tut_import)
                            st.success(f"✅ {nb_act + nb_cre} tuteur(s) activé(s) ({nb_cre} créé(s) car absents de l'EDT).")
                            st.rerun()
                    except Exception as e:
                        st.error(f"Erreur : {e}")
            dept_choisi = st.selectbox("1️⃣ Choisir le Département", DEPARTEMENTS, key="admin_select_dept")
            
            conn = get_connection()
            df_dept_ens = pd.read_sql("SELECT id, nom_prenom, est_tuteur FROM enseignants WHERE departement = ? ORDER BY nom_prenom", conn, params=(dept_choisi,))
            
            if df_dept_ens.empty:
                st.info(f"Aucun enseignant répertorié pour le département **{dept_choisi}**.")
            else:
                tous_noms = df_dept_ens['nom_prenom'].tolist()
                deja_tuteurs = df_dept_ens[df_dept_ens['est_tuteur'] == 1]['nom_prenom'].tolist()
                
                selection_tuteurs = st.multiselect(
                    f"2️⃣ Sélectionnez les Enseignants Tuteurs pour le département {dept_choisi} :",
                    options=tous_noms,
                    default=deja_tuteurs
                )
                
                if st.button(f"💾 Enregistrer les tuteurs pour {dept_choisi}"):
                    c = conn.cursor()
                    c.execute("UPDATE enseignants SET est_tuteur = 0 WHERE departement = ?", (dept_choisi,))
                    for nom_t in selection_tuteurs:
                        c.execute("UPDATE enseignants SET est_tuteur = 1 WHERE nom_prenom = ? AND departement = ?", (nom_t, dept_choisi))
                    conn.commit()
                    st.success(f"✅ Tuteurs enregistrés pour {dept_choisi} !")
                
                st.markdown("---")
                df_tuteurs_dept = pd.read_sql("""
                    SELECT nom_prenom AS [Nom et Prénom], departement AS [Département] 
                    FROM enseignants 
                    WHERE departement = ? AND est_tuteur = 1 
                    ORDER BY nom_prenom
                """, conn, params=(dept_choisi,))
                
                if not df_tuteurs_dept.empty:
                    output = io.BytesIO()
                    with pd.ExcelWriter(output, engine='openpyxl') as writer:
                        df_tuteurs_dept.to_excel(writer, index=False, sheet_name=f'Tuteurs_{dept_choisi}')
                    excel_data = output.getvalue()
                    
                    st.download_button(
                        label=f"📥 Télécharger la liste des tuteurs ({dept_choisi}) en Excel (.xlsx)",
                        data=excel_data,
                        file_name=f"tuteurs_departement_{dept_choisi}.xlsx",
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                    )
            conn.close()

        with tab4:
            st.subheader("📊 Historique Complet & Statistiques des Requêtes")
            
            conn = get_connection()
            query_hist = """
                SELECT r.id AS [ID Requête],
                       r.date_demande AS [Date Dépôt],
                       t.matricule AS [Matricule Étudiant],
                       t.nom_prenom AS [Nom & Prénom Étudiant],
                       t.departement AS [Département Étudiant],
                       t.promotion AS [Promotion],
                       t.groupe AS [Groupe],
                       t.sous_groupe AS [Sous-Groupe],
                       t.email AS [Email Étudiant],
                       t.telephone AS [Téléphone Étudiant],
                       e.nom_prenom AS [Nom & Prénom Enseignant Tuteur],
                       e.departement AS [Département Tuteur],
                       r.objet AS [Objet de la Demande],
                       r.statut AS [Statut de la Requête]
                FROM requetes r
                JOIN tutores t ON r.matricule_tutore = t.matricule
                JOIN enseignants e ON r.id_enseignant = e.id
                ORDER BY r.id DESC
            """
            df_historique = pd.read_sql(query_hist, conn)
            
            total_req = len(df_historique)
            if total_req > 0:
                nb_traitees = len(df_historique[df_historique['Statut de la Requête'] == 'Traitée'])
                nb_attente = len(df_historique[df_historique['Statut de la Requête'] != 'Traitée'])
            else:
                nb_traitees, nb_attente = 0, 0
            
            conn.close()
            
            col_s1, col_s2, col_s3 = st.columns(3)
            col_s1.metric("Total des requêtes déposées", total_req)
            col_s2.metric("Requêtes Traitées", nb_traitees)
            col_s3.metric("Requêtes en attente", nb_attente)
            
            st.markdown("---")
            
            if df_historique.empty:
                st.info("Aucune requête enregistrée dans l'historique pour le moment.")
            else:
                st.dataframe(df_historique, use_container_width=True)
                
                output_hist = io.BytesIO()
                with pd.ExcelWriter(output_hist, engine='openpyxl') as writer:
                    df_historique.to_excel(writer, index=False, sheet_name='Historique_Requetes')
                excel_hist_data = output_hist.getvalue()
                
                st.download_button(
                    label="📥 Télécharger l'historique complet en Excel (.xlsx)",
                    data=excel_hist_data,
                    file_name="historique_complet_requetes_tutorat.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                )

        with tab5:
            st.subheader("📋 Supervision Globale des Requêtes")
            conn = get_connection()
            df_all_req = pd.read_sql("""
                SELECT r.id, t.nom_prenom AS Etudiant, t.departement AS Dept, t.promotion AS Promo, 
                       e.nom_prenom AS Enseignant_Tuteur, r.objet, r.statut, r.date_demande 
                FROM requetes r
                JOIN tutores t ON r.matricule_tutore = t.matricule
                JOIN enseignants e ON r.id_enseignant = e.id
                ORDER BY r.id DESC
            """, conn)
            conn.close()
            st.dataframe(df_all_req, use_container_width=True)
            
            if df_all_req.empty:
                st.info("Aucune requête enregistrée pour le moment.")
            else:
                col_p1, col_p2, col_p3 = st.columns(3)
                col_p1.metric("Total des requêtes", len(df_all_req))
                col_p2.metric("✅ Traitées", int((df_all_req['statut'] == 'Traitée').sum()))
                col_p3.metric("⏳ En attente", int((df_all_req['statut'] != 'Traitée').sum()))
                st.dataframe(df_all_req, use_container_width=True)

                output_sup = io.BytesIO()
                with pd.ExcelWriter(output_sup, engine='openpyxl') as writer:
                    df_all_req.to_excel(writer, index=False, sheet_name='Supervision_Globale')
                st.download_button(
                    label="📥 Télécharger la supervision globale en Excel (.xlsx)",
                    data=output_sup.getvalue(),
                    file_name="supervision_globale_tutorat.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    key="dl_supervision_globale"
                )

        with tab6:
            st.subheader("💾 Sauvegarde et restauration de la base de données")
            st.warning("⚠️ Sur un hébergement en ligne (ex. Streamlit Community Cloud), le disque est **temporaire** : "
                       "la base SQLite et les documents joints sont effacés à chaque redémarrage ou redéploiement. "
                       "Téléchargez régulièrement une sauvegarde ; les étudiants, l'EDT et les tuteurs sont, eux, "
                       "rechargés automatiquement depuis les fichiers Excel du dépôt.")

            col_b1, col_b2, col_b3, col_b4 = st.columns(4)
            col_b1.metric("Étudiants", _compter("tutores"))
            col_b2.metric("Enseignants", _compter("enseignants"))
            col_b3.metric("Tuteurs actifs", _compter("enseignants", "WHERE est_tuteur = 1"))
            col_b4.metric("Requêtes", _compter("requetes"))
            st.caption(f"Base : `{DB_PATH}` — lignes d'EDT : {_compter('emploi_du_temps')}")
            for _msg_amorcage in st.session_state.get("rapport_amorcage", []):
                st.caption(_msg_amorcage)

            st.markdown("#### 1️⃣ Télécharger une sauvegarde")
            if os.path.exists(DB_PATH):
                with open(DB_PATH, "rb") as f_db:
                    octets_db = f_db.read()
                st.download_button(
                    label="📥 Télécharger la base complète (.db)",
                    data=octets_db,
                    file_name=f"sauvegarde_tutorat_{datetime.now().strftime('%Y%m%d_%H%M')}.db",
                    mime="application/octet-stream",
                    key="dl_sauvegarde_db"
                )

            st.markdown("#### 2️⃣ Restaurer une sauvegarde")
            fichier_db = st.file_uploader("Fichier de sauvegarde (.db)", type=["db"], key="up_restauration_db")
            confirmer_restauration = st.checkbox("Je confirme le remplacement de la base actuelle par ce fichier.", key="chk_restauration")
            if fichier_db is not None and st.button("♻️ Restaurer cette sauvegarde", disabled=not confirmer_restauration, key="btn_restauration"):
                chemin_tmp = DB_PATH + ".tmp"
                try:
                    with open(chemin_tmp, "wb") as f_tmp:
                        f_tmp.write(fichier_db.getbuffer())
                    conn_test = sqlite3.connect(chemin_tmp)
                    tables_ok = {r[0] for r in conn_test.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                    conn_test.close()
                    manquantes = {"tutores", "enseignants", "emploi_du_temps", "requetes"} - tables_ok
                    if manquantes:
                        os.remove(chemin_tmp)
                        st.error("Fichier invalide : tables absentes (" + ", ".join(sorted(manquantes)) + ").")
                    else:
                        if os.path.exists(DB_PATH):
                            os.replace(DB_PATH, DB_PATH + ".bak")
                        os.replace(chemin_tmp, DB_PATH)
                        st.success("✅ Base restaurée (l'ancienne base est conservée sous .bak).")
                        st.rerun()
                except Exception as e:
                    st.error(f"Restauration impossible : {e}")

            st.markdown("#### 3️⃣ Recharger depuis les fichiers Excel du dépôt")
            fichiers_dep = chercher_fichiers()
            for role, libelle in [("etudiants", "Étudiants"), ("tuteurs", "Tuteurs"), ("edt", "Emploi du temps")]:
                st.markdown(f"- {'✅' if fichiers_dep[role] else '❌'} {libelle} : "
                            + (f"`{fichiers_dep[role].name}`" if fichiers_dep[role] else "introuvable"))
            st.caption("Étudiants et tuteurs sont mis à jour sans suppression ; l'EDT est remplacé (comme l'import administrateur). "
                       "Les requêtes déjà déposées ne sont jamais supprimées.")
            if st.button("🔄 Recharger tous les fichiers du dépôt", key="btn_recharger_depot"):
                for msg in amorcer_depuis_fichiers(forcer=True):
                    (st.error if msg.startswith("❌") else st.success)(msg)


        with tab7:
            st.subheader("🔐 Demandes de réinitialisation des mots de passe enseignants")
            st.info(
                "Lorsqu'un enseignant oublie son mot de passe, il envoie une demande depuis son espace. "
                "Après vérification de son identité, l'administrateur autorise la réinitialisation. "
                "L'enseignant pourra alors créer un nouveau mot de passe lors de sa prochaine connexion."
            )
            conn = get_connection()
            demandes_reset = pd.read_sql(
                """
                SELECT d.id AS ID,
                       e.nom_prenom AS Enseignant,
                       e.departement AS Département,
                       d.date_demande AS [Date de la demande],
                       d.statut AS Statut
                FROM demandes_reinitialisation_enseignants d
                JOIN enseignants e ON e.id = d.id_enseignant
                WHERE d.statut = 'En attente'
                ORDER BY d.id DESC
                """,
                conn
            )
            conn.close()

            if demandes_reset.empty:
                st.success("Aucune demande de réinitialisation en attente.")
            else:
                st.dataframe(demandes_reset, use_container_width=True, hide_index=True)
                for _, demande_reset in demandes_reset.iterrows():
                    id_demande_reset = int(demande_reset["ID"])
                    with st.container(border=True):
                        st.markdown(
                            f"**{demande_reset['Enseignant']}** — "
                            f"{demande_reset['Département']}  "
                            f"\nDemande du : {demande_reset['Date de la demande']}"
                        )
                        st.warning(
                            "Vérifiez l'identité de l'enseignant avant d'autoriser cette opération. "
                            "Son ancien mot de passe sera invalidé."
                        )
                        if st.button(
                            "✅ Autoriser la réinitialisation",
                            key=f"admin_approuver_reset_{id_demande_reset}"
                        ):
                            conn = get_connection()
                            c = conn.cursor()
                            id_enseignant_reset = c.execute(
                                "SELECT id_enseignant FROM demandes_reinitialisation_enseignants WHERE id = ? AND statut = 'En attente'",
                                (id_demande_reset,)
                            ).fetchone()
                            if id_enseignant_reset:
                                c.execute(
                                    "DELETE FROM authentification_enseignants WHERE id_enseignant = ?",
                                    (id_enseignant_reset[0],)
                                )
                                c.execute(
                                    "UPDATE demandes_reinitialisation_enseignants SET statut = 'Approuvée', date_traitement = ? WHERE id = ?",
                                    (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), id_demande_reset)
                                )
                                conn.commit()
                                conn.close()
                                st.success(
                                    "Réinitialisation autorisée. L'enseignant pourra définir un nouveau mot de passe."
                                )
                                st.rerun()
                            else:
                                conn.close()
                                st.warning("Cette demande a déjà été traitée.")

        with tab8:
            st.subheader("🎓 Demandes de réinitialisation des mots de passe étudiants")
            st.info(
                "L'étudiant demande la réinitialisation depuis son espace avec son matricule. "
                "Vérifiez son identité à partir de la liste officielle avant d'autoriser l'opération. "
                "Il pourra ensuite créer un nouveau mot de passe à sa prochaine connexion."
            )
            conn = get_connection()
            demandes_reset_etu = pd.read_sql(
                """SELECT d.id AS ID, d.matricule AS Matricule,
                          t.nom_prenom AS Étudiant, t.promotion AS Promotion,
                          t.departement AS Département,
                          d.date_demande AS [Date de la demande], d.statut AS Statut
                   FROM demandes_reinitialisation_etudiants d
                   JOIN tutores t ON t.matricule = d.matricule
                   WHERE d.statut = 'En attente'
                   ORDER BY d.id DESC""",
                conn
            )
            conn.close()

            if demandes_reset_etu.empty:
                st.success("Aucune demande de réinitialisation étudiante en attente.")
            else:
                st.dataframe(demandes_reset_etu, use_container_width=True, hide_index=True)
                for _, demande_etu in demandes_reset_etu.iterrows():
                    id_demande_etu = int(demande_etu["ID"])
                    matricule_reset_etu = str(demande_etu["Matricule"])
                    with st.container(border=True):
                        st.markdown(
                            f"**{demande_etu['Étudiant']}** — Matricule : **{matricule_reset_etu}**  \n"
                            f"Promotion : {demande_etu['Promotion']} — Département : {demande_etu['Département']}  \n"
                            f"Demande du : {demande_etu['Date de la demande']}"
                        )
                        st.warning("Vérifiez l'identité de l'étudiant avant d'autoriser cette opération. Son ancien mot de passe sera invalidé.")
                        if st.button("✅ Autoriser la réinitialisation", key=f"admin_approuver_reset_etu_{id_demande_etu}"):
                            conn = get_connection()
                            c = conn.cursor()
                            demande_existante = c.execute(
                                "SELECT matricule FROM demandes_reinitialisation_etudiants WHERE id = ? AND statut = 'En attente'",
                                (id_demande_etu,)
                            ).fetchone()
                            if demande_existante:
                                c.execute(
                                    "DELETE FROM authentification_etudiants WHERE matricule = ?",
                                    (demande_existante[0],)
                                )
                                c.execute(
                                    "UPDATE demandes_reinitialisation_etudiants SET statut = 'Approuvée', date_traitement = ? WHERE id = ?",
                                    (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), id_demande_etu)
                                )
                                conn.commit()
                                conn.close()
                                st.success("Réinitialisation autorisée. L'étudiant pourra définir un nouveau mot de passe.")
                                st.rerun()
                            else:
                                conn.close()
                                st.warning("Cette demande a déjà été traitée.")



        with tab_groupes:
            st.subheader("🧩 Répartition des étudiants par groupe et affectation des enseignants tuteurs")
            st.info(
                "Chaque groupe est identifié par le Département + la Promotion + le Groupe. "
                "Vous pouvez affecter plusieurs enseignants tuteurs au même groupe. "
                "Les sous-groupes restent rattachés à tous les tuteurs du groupe."
            )

            conn = get_connection()
            groupes_df = pd.read_sql("""
                SELECT departement AS Département, promotion AS Promotion,
                       groupe AS Groupe, COUNT(*) AS Effectif
                FROM tutores
                WHERE TRIM(COALESCE(groupe, '')) <> ''
                GROUP BY departement, promotion, groupe
                ORDER BY departement, promotion, groupe
            """, conn)

            affectations_existantes = pd.read_sql("""
                SELECT ag.departement, ag.promotion, ag.groupe,
                       ag.id_enseignant, e.nom_prenom AS enseignant
                FROM affectations_groupes ag
                JOIN enseignants e ON e.id = ag.id_enseignant
                ORDER BY e.nom_prenom
            """, conn)
            conn.close()

            if groupes_df.empty:
                st.warning("Aucun groupe étudiant n'est disponible. Importez d'abord le fichier Excel des étudiants.")
            else:
                st.markdown("#### État actuel des groupes")
                resume_affectations = (
                    affectations_existantes.groupby(
                        ["departement", "promotion", "groupe"]
                    )["enseignant"].apply(lambda x: " ; ".join(sorted(set(x)))).reset_index()
                    if not affectations_existantes.empty
                    else pd.DataFrame(columns=["departement", "promotion", "groupe", "enseignant"])
                )
                vue_groupes = groupes_df.merge(
                    resume_affectations,
                    left_on=["Département", "Promotion", "Groupe"],
                    right_on=["departement", "promotion", "groupe"],
                    how="left"
                )
                vue_groupes = vue_groupes[["Département", "Promotion", "Groupe", "Effectif", "enseignant"]]
                vue_groupes = vue_groupes.rename(columns={"enseignant": "Enseignant(s) tuteur(s)"})
                st.dataframe(vue_groupes.fillna("Non affecté"), use_container_width=True, hide_index=True)

                st.markdown("---")
                st.markdown("#### Affecter plusieurs enseignants tuteurs à un même groupe")
                st.caption(
                    "Pour chaque groupe, sélectionnez un ou plusieurs tuteurs. "
                    "Les affectations déjà enregistrées sont présélectionnées. "
                    "Vous pouvez ajouter ou retirer un tuteur sans modifier les autres groupes."
                )

                selections_affectations = []
                for _, groupe_row in groupes_df.iterrows():
                    dept_g = str(groupe_row["Département"])
                    promo_g = str(groupe_row["Promotion"])
                    groupe_g = str(groupe_row["Groupe"])
                    effectif_g = int(groupe_row["Effectif"])

                    conn_g = get_connection()
                    enseignants_g = pd.read_sql(
                        """SELECT id, nom_prenom FROM enseignants
                           WHERE est_tuteur = 1 AND departement = ?
                           ORDER BY nom_prenom""",
                        conn_g, params=(dept_g,)
                    )
                    affectations_g = conn_g.execute(
                        """SELECT id_enseignant FROM affectations_groupes
                           WHERE departement = ? AND promotion = ? AND groupe = ?""",
                        (dept_g, promo_g, groupe_g)
                    ).fetchall()
                    conn_g.close()

                    libelle_groupe = f"{dept_g} | {promo_g} | {groupe_g} — {effectif_g} étudiant(s)"
                    if enseignants_g.empty:
                        st.warning(f"{libelle_groupe} : aucun tuteur actif dans ce département.")
                        selections_affectations.append((dept_g, promo_g, groupe_g, []))
                        continue

                    noms_par_id = {
                        int(row["id"]): str(row["nom_prenom"])
                        for _, row in enseignants_g.iterrows()
                    }
                    options_ids = list(noms_par_id.keys())
                    ids_actuels = [int(x[0]) for x in affectations_g if int(x[0]) in options_ids]
                    libelles_par_id = {
                        ident: f"{noms_par_id[ident]} (ID {ident})"
                        for ident in options_ids
                    }
                    libelles_options = [libelles_par_id[i] for i in options_ids]
                    libelles_defaut = [libelles_par_id[i] for i in ids_actuels]

                    choix_noms = st.multiselect(
                        libelle_groupe,
                        options=libelles_options,
                        default=libelles_defaut,
                        key=f"affectations_multiples_{dept_g}_{promo_g}_{groupe_g}"
                    )
                    ids_choisis = [
                        int(libelle.rsplit("ID ", 1)[1].rstrip(")"))
                        for libelle in choix_noms
                    ]
                    selections_affectations.append((dept_g, promo_g, groupe_g, ids_choisis))

                if st.button("💾 Enregistrer toutes les affectations des groupes", key="btn_enregistrer_affectations_multiples"):
                    conn = get_connection()
                    c = conn.cursor()
                    date_aff = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    for dept_g, promo_g, groupe_g, ids_choisis in selections_affectations:
                        # On ne touche qu'aux affectations du groupe concerné.
                        c.execute(
                            "DELETE FROM affectations_groupes WHERE departement = ? AND promotion = ? AND groupe = ?",
                            (dept_g, promo_g, groupe_g)
                        )
                        for id_choisi in sorted(set(ids_choisis)):
                            c.execute(
                                """INSERT OR IGNORE INTO affectations_groupes
                                   (departement, promotion, groupe, id_enseignant, date_affectation)
                                   VALUES (?, ?, ?, ?, ?)""",
                                (dept_g, promo_g, groupe_g, id_choisi, date_aff)
                            )
                    conn.commit()
                    conn.close()
                    st.success("Toutes les affectations multiples ont été enregistrées.")
                    st.rerun()

                st.markdown("---")
                st.markdown("#### Export de la répartition")
                conn = get_connection()
                export_groupes = pd.read_sql("""
                    SELECT t.departement AS Département, t.promotion AS Promotion,
                           t.groupe AS Groupe, t.sous_groupe AS [Sous-groupe],
                           t.matricule AS Matricule, t.nom_prenom AS [Nom et prénom],
                           COALESCE(GROUP_CONCAT(DISTINCT e.nom_prenom), 'Non affecté') AS [Enseignant(s) tuteur(s)]
                    FROM tutores t
                    LEFT JOIN affectations_groupes ag
                      ON ag.departement = t.departement
                     AND ag.promotion = t.promotion
                     AND ag.groupe = t.groupe
                    LEFT JOIN enseignants e ON e.id = ag.id_enseignant
                    GROUP BY t.matricule, t.nom_prenom, t.departement, t.promotion,
                             t.groupe, t.sous_groupe
                    ORDER BY t.departement, t.promotion, t.groupe, t.sous_groupe, t.nom_prenom
                """, conn)
                conn.close()
                st.dataframe(export_groupes, use_container_width=True, hide_index=True)
                output_rep = io.BytesIO()
                with pd.ExcelWriter(output_rep, engine="openpyxl") as writer:
                    export_groupes.to_excel(writer, index=False, sheet_name="Repartition_Tutorat")
                st.download_button(
                    "📥 Télécharger la répartition complète en Excel",
                    data=output_rep.getvalue(),
                    file_name="repartition_etudiants_tuteurs.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    key="dl_repartition_groupes"
                )
