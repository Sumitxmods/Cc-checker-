# SUMIT Key System

## 1. Firebase
1. console.firebase.google.com > project banao > Firestore Database > Create (production mode).
2. Project settings > Service accounts > **Generate new private key**. JSON file milegi.
3. Ye file GitHub par KABHI upload mat karna.

(Web wala `firebaseConfig` backend mein nahi lagta, service account lagta hai.)

## 2. Render
1. Saari files GitHub repo (private) mein daalo.
2. Render > New > Blueprint > repo select karo.
3. Env vars:
   - `ADMIN_KEY`: apna lamba password (dashboard login)
   - `API_SECRET`: app wali secret key
   - `FIREBASE_SERVICE_ACCOUNT`: JSON file ka poora content paste karo

## 3. API
Generate (admin key):

    https://APP.onrender.com/ggenpro-sumit/ADMIN_KEY?quantity=1&devices=1&hours=24&user=test

Verify (API secret):

    https://APP.onrender.com/verifyyy-sumit/API_SECRET?key=SUMIT-ABCD-1234&device=DEVICE_ID

Better (secret URL/logs mein nahi aata): POST JSON `{"key":"...","device":"..."}`
with header `X-Api-Secret: API_SECRET`.
