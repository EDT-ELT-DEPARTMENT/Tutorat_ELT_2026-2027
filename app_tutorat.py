import streamlit as st
import sqlite3
import pandas as pd
from datetime import datetime
import os
import io

# --- CONFIGURATION DE LA PAGE ---
st.set_page_config(
    page_title="Plateforme de Tutorat - FGE UDL-SBA", 
    page_icon="🎓", 
    layout="wide"
)

DEPARTEMENTS = ["ELT", "AUTO", "ELN", "TLC"]
DOSSIER_DOCS = "documents_tutorat"
os.makedirs(DOSSIER_DOCS, exist_ok=True)

# --- INITIALISATION DE LA BASE DE DONNÉES LOCALE (SQLite) ---
def init_db():
    conn = sqlite3.connect("tutorat_fge_v5.db")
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
    conn.commit()
    conn.close()

init_db()

def get_connection():
    return sqlite3.connect("tutorat_fge_v5.db")

def normaliser_departement(val):
    v = str(val).strip().upper()
    if "ELECTRO" in v or v == "ELT":
        return "ELT"
    elif "AUTO" in v:
        return "AUTO"
    elif "ELECTRON" in v or v == "ELN":
        return "ELN"
    elif "TELECOM" in v or v == "TLC" or "TÉLÉCOM" in v:
        return "TLC"
    return v if v in DEPARTEMENTS else "ELT"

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

# ==========================================
# 2. ESPACE ÉTUDIANT
# ==========================================
elif menu == "👨‍🎓 Espace Étudiant":
    st.title("👨‍🎓 Espace Étudiant - Gestion & Requêtes Ciblées")
    tab1, tab2 = st.tabs(["📝 Mon Profil (Auto-complétion)", "💬 Demande de Soutien & Téléchargement"])
    
    with tab1:
        st.subheader("Identification par Matricule")
        st.info("💡 Tapez votre **Matricule** et appuyez sur Entrée : vos informations s'affichent automatiquement.")
        
        matricule_input = st.text_input("Entrez votre Matricule *", key="mat_prof").strip()
        
        etudiant_trouve = None
        if matricule_input:
            conn = get_connection()
            df_etu = pd.read_sql("SELECT * FROM tutores WHERE matricule = ?", conn, params=(matricule_input,))
            conn.close()
            if not df_etu.empty:
                etudiant_trouve = df_etu.iloc[0]
                st.success(f"✅ Étudiant reconnu : **{etudiant_trouve['nom_prenom']}** | Promo: **{etudiant_trouve['promotion']}** | Groupe: **{etudiant_trouve['groupe']}** | S-Grp: **{etudiant_trouve['sous_groupe']}**")
            else:
                st.warning("⚠️ Matricule non trouvé. Enregistrez votre fiche ci-dessous.")

        def_nom = etudiant_trouve['nom_prenom'] if etudiant_trouve is not None else ""
        def_email = etudiant_trouve['email'] if etudiant_trouve is not None else ""
        def_tel = etudiant_trouve['telephone'] if etudiant_trouve is not None else ""
        def_promo = etudiant_trouve['promotion'] if etudiant_trouve is not None else ""
        def_grp = etudiant_trouve['groupe'] if etudiant_trouve is not None else ""
        def_sgrp = etudiant_trouve['sous_groupe'] if etudiant_trouve is not None else ""
        def_dept = etudiant_trouve['departement'] if (etudiant_trouve is not None and etudiant_trouve['departement'] in DEPARTEMENTS) else "ELT"
        idx_dept = DEPARTEMENTS.index(def_dept)

        with st.form("form_profil_etu"):
            nom = st.text_input("Nom et Prénom *", value=def_nom)
            col_d, col_p = st.columns(2)
            with col_d:
                dept = st.selectbox("Département", DEPARTEMENTS, index=idx_dept)
            with col_p:
                promo = st.text_input("Promotion (ex: ING1, M1...)", value=def_promo)
            
            col_g, col_sg = st.columns(2)
            with col_g:
                groupe = st.text_input("Groupe", value=def_grp)
            with col_sg:
                sous_groupe = st.text_input("Sous-groupe", value=def_sgrp)
            
            col_e, col_t = st.columns(2)
            with col_e:
                email = st.text_input("Email personnel", value=def_email)
            with col_t:
                tel = st.text_input("N° de Téléphone", value=def_tel)
            
            if st.form_submit_button("Enregistrer / Mettre à jour mon profil"):
                if matricule_input and nom:
                    conn = get_connection()
                    c = conn.cursor()
                    c.execute("""INSERT OR REPLACE INTO tutores (matricule, nom_prenom, email, telephone, promotion, groupe, sous_groupe, departement)
                                 VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                              (matricule_input, nom, email, tel, promo, groupe, sous_groupe, dept))
                    conn.commit()
                    conn.close()
                    st.success("Profil enregistré avec succès !")
                else:
                    st.error("Veuillez renseigner le matricule et le nom.")

    with tab2:
        st.subheader("💬 Envoyer une requête et récupérer les réponses / documents")
        mat_req = st.text_input("Confirmez votre Matricule *", key="mat_demande").strip()
        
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
            tuteurs_df = pd.read_sql("SELECT id, nom_prenom, departement FROM enseignants WHERE est_tuteur = 1 AND departement = ? ORDER BY nom_prenom", 
                                     conn, params=(etu_req['departement'],))
            if tuteurs_df.empty:
                tuteurs_df = pd.read_sql("SELECT id, nom_prenom, departement FROM enseignants WHERE est_tuteur = 1 ORDER BY nom_prenom", conn)
            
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
                
                if not tuteurs_df.empty:
                    options_tut = tuteurs_df['id'].astype(str) + " - " + tuteurs_df['nom_prenom'] + " [" + tuteurs_df['departement'] + "]"
                    choix_ens = st.selectbox("Choisir l'Enseignant Tuteur", options_tut)
                else:
                    st.error("⚠️ Aucun enseignant tuteur actif.")
                    choix_ens = None

                objet = st.text_input("Objet de la demande (ex: Demande de document, correction TD...)")
                message = st.text_area("Votre message / description détaillée")
                
                if st.form_submit_button("Envoyer la requête en privé"):
                    if objet and message and choix_ens:
                        id_e = int(choix_ens.split(" - ")[0])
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
    
    conn = get_connection()
    filtre_dept_prof = st.selectbox("Filtrer par Département", ["Tous"] + DEPARTEMENTS)
    
    if filtre_dept_prof == "Tous":
        ens_df = pd.read_sql("SELECT id, nom_prenom, departement FROM enseignants WHERE est_tuteur = 1 ORDER BY nom_prenom", conn)
    else:
        ens_df = pd.read_sql("SELECT id, nom_prenom, departement FROM enseignants WHERE est_tuteur = 1 AND departement = ? ORDER BY nom_prenom", conn, params=(filtre_dept_prof,))
    conn.close()
    
    if ens_df.empty:
        st.info("⚠️ Aucun Enseignant Tuteur actif trouvé.")
    else:
        choix_prof = st.selectbox("Sélectionnez votre nom (Enseignant Tuteur)", ens_df['id'].astype(str) + " - " + ens_df['nom_prenom'] + " (" + ens_df['departement'] + ")")
        id_prof = int(choix_prof.split(" - ")[0])
        nom_prof_selectionne = choix_prof.split(" - ")[1].split(" (")[0]
        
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
            ORDER BY r.id DESC
        """
        mes_requetes_prof = pd.read_sql(query, conn, params=(id_prof,))
        conn.close()
        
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
                        
                        c.execute("UPDATE requetes SET reponse_enseignant = ?, document_joint = ?, statut = ? WHERE id = ? AND id_enseignant = ?",
                                  (reponse_texte, chemin_doc_sauvegarde, statut_choix, id_req, id_prof))
                    else:
                        c.execute("UPDATE requetes SET reponse_enseignant = ?, statut = ? WHERE id = ? AND id_enseignant = ?",
                                  (reponse_texte, statut_choix, id_req, id_prof))
                                  
                    conn.commit()
                    conn.close()
                    st.success(f"✅ Requête #{id_req} mise à jour avec le statut : **{statut_choix}** !")
                    st.rerun()

# ==========================================
# 4. ESPACE ADMINISTRATION
# ==========================================
elif menu == "⚙️ Administration":
    st.title("⚙️ Administration de la Plateforme")
    
    ADMIN_PASSWORD = "admin"
    password_input = st.text_input("Mot de passe administrateur", type="password")
    
    if password_input != ADMIN_PASSWORD:
        if password_input != "":
            st.error("❌ Mot de passe incorrect.")
        st.info("🔒 Saisissez le mot de passe administrateur.")
    else:
        st.success("✅ Accès administrateur autorisé.")
        
        tab1, tab2, tab3, tab4, tab5 = st.tabs([
            "📥 Import Étudiants", 
            "📅 Importer EDT & Enseignants", 
            "👥 Activer les Tuteurs", 
            "📊 Historique & Stats",
            "📋 Supervision Globale"
        ])
        
        with tab1:
            st.subheader("Importer la liste des étudiants")
            uploaded_file = st.file_uploader("Fichier Excel étudiants", type=["csv", "xlsx"], key="up_etu")
            if uploaded_file is not None:
                try:
                    df_import = pd.read_csv(uploaded_file) if uploaded_file.name.endswith('.csv') else pd.read_excel(uploaded_file)
                    st.write("Aperçu :", df_import.head())
                    if st.button("Lancer l'importation étudiants"):
                        conn = get_connection()
                        c = conn.cursor()
                        importes, mis_a_jour = 0, 0
                        for _, row in df_import.iterrows():
                            mat = str(row['Matricule étudiant']).strip()
                            nom_complet = f"{str(row['Nom']).strip()} {str(row['Prénom']).strip()}"
                            email = str(row.get('Email personnel', '')).strip()
                            tel = str(row.get('Numéro de téléphone', '')).strip()
                            promo = str(row.get('Promotion', '')).strip()
                            groupe = str(row.get('Groupe', '')).strip()
                            sous_groupe = str(row.get('Sous-groupe', '')).strip()
                            dept = normaliser_departement(row.get('Département', 'ELT'))
                            
                            c.execute("SELECT matricule FROM tutores WHERE matricule = ?", (mat,))
                            if c.fetchone():
                                c.execute("""UPDATE tutores SET nom_prenom=?, email=?, telephone=?, promotion=?, groupe=?, sous_groupe=?, departement=? WHERE matricule=?""",
                                          (nom_complet, email, tel, promo, groupe, sous_groupe, dept, mat))
                                mis_a_jour += 1
                            else:
                                c.execute("INSERT INTO tutores VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                                          (mat, nom_complet, email, tel, promo, groupe, sous_groupe, dept))
                                importes += 1
                        conn.commit()
                        conn.close()
                        st.success(f"✅ Import terminé : {importes} ajoutés, {mis_a_jour} mis à jour.")
                except Exception as e:
                    st.error(f"Erreur : {e}")

        with tab2:
            st.subheader("Importer le fichier Emploi du Temps (`dataEDT-ELT-S1-2027.xlsx`)")
            edt_file = st.file_uploader("Choisir le fichier dataEDT", type=["xlsx", "csv"], key="up_edt")
            if edt_file is not None:
                try:
                    df_edt = pd.read_csv(edt_file) if edt_file.name.endswith('.csv') else pd.read_excel(edt_file)
                    st.write("Aperçu du fichier EDT :", df_edt.head())
                    
                    if st.button("Importer l'EDT et extraire les enseignants/matières"):
                        conn = get_connection()
                        c = conn.cursor()
                        c.execute("DELETE FROM emploi_du_temps")
                        
                        count = 0
                        for _, row in df_edt.iterrows():
                            ens = str(row['Enseignements']).strip()
                            code = str(row['Code']).strip()
                            prof = str(row['Enseignants']).strip()
                            horaire = str(row['Horaire']).strip()
                            jour = str(row['Jours']).strip()
                            lieu = str(row['Lieu']).strip()
                            promo = str(row['Promotion']).strip()
                            groupe = str(row.get('Groupe', '')).strip()
                            s_groupe = str(row.get('Sous-groupe', '')).strip()
                            dept = normaliser_departement(row.get('Département', 'ELT'))
                            
                            c.execute("""INSERT INTO emploi_du_temps (enseignement, code, enseignant, horaire, jour, lieu, promotion, groupe, sous_groupe, departement) 
                                         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                                      (ens, code, prof, horaire, jour, lieu, promo, groupe, s_groupe, dept))
                            
                            c.execute("INSERT OR IGNORE INTO matieres (code, intitule, semestre, departement, promotion) VALUES (?, ?, ?, ?, ?)",
                                      (code, ens, "S1", dept, promo))
                            
                            if prof and prof.lower() != "nan":
                                c.execute("SELECT id FROM enseignants WHERE nom_prenom = ? AND departement = ?", (prof, dept))
                                if not c.fetchone():
                                    c.execute("INSERT INTO enseignants (nom_prenom, departement, est_tuteur) VALUES (?, ?, 0)", (prof, dept))
                            
                            count += 1
                            
                        conn.commit()
                        conn.close()
                        st.success(f"✅ Emploi du temps importé ({count} lignes) !")
                except Exception as e:
                    st.error(f"Erreur : {e}")

        with tab3:
            st.subheader("👥 Sélection progressive et Export Excel des Enseignants Tuteurs")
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