# LightRAG Db2 Demo -instanssit (OpenShift)

Kaikki instanssit pyörivät OpenShift-klusterissa nimiavaruudessa `db2-rag` ja käyttävät IBM Db2 -tietokantaa graafi-, vektori- ja dokumenttitallennukseen.

---

### 1. Pääinstanssi (Default) – Rikostutkinta
- **Teema / Aineisto:** Rikostutkinta – Northstar Logistics (45 lähdedokumenttia: lausunnot, lokit, tekniset havainnot)
- **Explorer:** https://lightrag-db2-rag.techdemowxai1-6ba605898783d0cf0dd66fd0aeba415b-0000.eu-de.containers.appdomain.cloud/explorer/index.html
- **API Swagger:** https://lightrag-db2-rag.techdemowxai1-6ba605898783d0cf0dd66fd0aeba415b-0000.eu-de.containers.appdomain.cloud/docs

---

### 2. Demo 1 – Kunnossapito
- **Teema / Aineisto:** Kunnossapito – P4-tuotantolinja (vikatilanteiden juurisyyanalyysi, huoltolokit, mittaukset)
- **Explorer:** https://lightrag-demo1-db2-rag.techdemowxai1-6ba605898783d0cf0dd66fd0aeba415b-0000.eu-de.containers.appdomain.cloud/explorer/index.html
- **API Swagger:** https://lightrag-demo1-db2-rag.techdemowxai1-6ba605898783d0cf0dd66fd0aeba415b-0000.eu-de.containers.appdomain.cloud/docs

---

### 3. Demo 2 – Mielenterveystilastot (THL Sotkanet)
- **Teema / Aineisto:** Mielenterveys – THL Sotkanet -tilastot (333 dokumenttia, mielenterveyden indikaattorit hyvinvointialueittain ja ikäryhmittäin 2019–2025)
- **Explorer:** https://lightrag-demo2-db2-rag.techdemowxai1-6ba605898783d0cf0dd66fd0aeba415b-0000.eu-de.containers.appdomain.cloud/explorer/index.html
- **API Swagger:** https://lightrag-demo2-db2-rag.techdemowxai1-6ba605898783d0cf0dd66fd0aeba415b-0000.eu-de.containers.appdomain.cloud/docs

---

### 4. Demo 3 – Tietoturvapoikkeama
- **Teema / Aineisto:** Tietoturvapoikkeama – NordVale Oy (hyökkäyksen eteneminen, vaarantuneet tilit ja järjestelmät, lokit)
- **Explorer:** https://lightrag-demo3-db2-rag.techdemowxai1-6ba605898783d0cf0dd66fd0aeba415b-0000.eu-de.containers.appdomain.cloud/explorer/index.html
- **API Swagger:** https://lightrag-demo3-db2-rag.techdemowxai1-6ba605898783d0cf0dd66fd0aeba415b-0000.eu-de.containers.appdomain.cloud/docs

---

### 5. Demo 4 – Venäläinen taktiikka
- **Teema / Aineisto:** Venäläinen taktiikka – ATP 7-100.1 (Yhdysvaltain armeijan julkinen doktriinikäsikirja maavoimien taktiikasta ja rakenteista)
- **Explorer:** https://lightrag-demo4-db2-rag.techdemowxai1-6ba605898783d0cf0dd66fd0aeba415b-0000.eu-de.containers.appdomain.cloud/explorer/index.html
- **API Swagger:** https://lightrag-demo4-db2-rag.techdemowxai1-6ba605898783d0cf0dd66fd0aeba415b-0000.eu-de.containers.appdomain.cloud/docs

---

### 6. Demo 5 – Tyhjä / Kokeiluympäristö (demo5)
- **Teema / Aineisto:** Täysin tyhjä instanssi (0 dokumenttia, 0 entiteettiä) kokeiluja ja suomenkielisten promptien testausta varten.
- **Explorer:** https://lightrag-demo5-db2-rag.techdemowxai1-6ba605898783d0cf0dd66fd0aeba415b-0000.eu-de.containers.appdomain.cloud/explorer/index.html
- **API Swagger:** https://lightrag-demo5-db2-rag.techdemowxai1-6ba605898783d0cf0dd66fd0aeba415b-0000.eu-de.containers.appdomain.cloud/docs

---

## Db2-tietokannan tarkastelu DBeaverilla

Db2-palvelu (`db2:50000`) ei ole suoraan julkisessa verkossa, joten yhteys avataan paikallisesta koneesta OpenShiftin port-forwardilla.

### 1. Avaa port-forward (terminaalissa / bashissa)

Kirjaudu ensin OpenShiftiin (`oc login ...`), ja aja sitten:

```bash
oc port-forward -n db2-rag svc/db2 50000:50000
```
> *Pidä tämä terminaali-ikkuna auki taustalla niin kauan kuin käytät DBeaveria.*

### 2. DBeaver-yhteysasetukset

- **Database / Driver:** `Db2 for LUW` (tai `IBM Db2`)
- **Host:** `localhost` (tai `127.0.0.1`)
- **Port:** `50000`
- **Database:** `RAGDB`
- **Username:** `db2inst1`
- **Password:** Db2-salasana (haettavissa klusterista: `oc get secret db2-secret -n db2-rag -o jsonpath='{.data.DB2INST1_PASSWORD}' | base64 -d`)

### 3. Keskeiset taulut ja skeemat DBeaverissa

Skeema: `LIGHTRAG`
- `LIGHTRAG_DOC_STATUS` – dokumenttien tila ja käsittelyhistoria
- `LIGHTRAG_DOC_FULL` / `LIGHTRAG_TEXT_CHUNKS` – dokumenttitekstit ja chunkit
- `LIGHTRAG_VDB_ENTITIES` / `LIGHTRAG_VDB_RELATIONSHIPS` – vektorit ja upotukset
- `LIGHTRAG_GRAPH_NODES` / `LIGHTRAG_GRAPH_EDGES` – graafin solmut ja suhteet
- `EXPLORER_ITEMS` – Explorerin rikastetut tapahtumat (`event`), paikat (`place`) ja admin-asetukset (`admin`) per työtila (`WORKSPACE`)
