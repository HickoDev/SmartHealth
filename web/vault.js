"use strict";
function localKeys(userId) {
  return new Promise((resolve, reject) => {
    const open = indexedDB.open("smarthealth-keys", 1);
    open.onupgradeneeded = () => open.result.createObjectStore("identities");
    open.onerror = () => reject(open.error);
    open.onsuccess = async () => {
      const db = open.result;
      const read = () =>
        new Promise((ok, fail) => {
          const req = db
            .transaction("identities")
            .objectStore("identities")
            .get(userId);
          req.onsuccess = () => ok(req.result);
          req.onerror = () => fail(req.error);
        });
      try {
        let pair = await read();
        if (!pair) {
          const candidate = await crypto.subtle.generateKey(
            {
              name: "RSA-OAEP",
              modulusLength: 2048,
              publicExponent: new Uint8Array([1, 0, 1]),
              hash: "SHA-256",
            },
            false,
            ["wrapKey", "unwrapKey"],
          );
          try {
            await new Promise((ok, fail) => {
              const tx = db.transaction("identities", "readwrite");
              tx.objectStore("identities").add(candidate, userId);
              tx.oncomplete = ok;
              tx.onabort = () => fail(tx.error);
            });
            pair = candidate;
          } catch (err) {
            pair = await read();
            if (!pair) throw err;
          }
        }
        resolve(pair);
      } catch (e) {
        reject(e);
      } finally {
        db.close();
      }
    };
  });
}
const binary64 = (buf) => btoa(String.fromCharCode(...new Uint8Array(buf)));
const un64 = (str) => Uint8Array.from(atob(str), (v) => v.charCodeAt(0));
async function getVault(userId, pid) {
  const pair = await localKeys(userId);
  await api("keys", {
    key: await crypto.subtle.exportKey("jwk", pair.publicKey),
  });
  const info = await api("patients/" + pid + "/documents");
  for (const item of info.items) {
    try {
      const key = await crypto.subtle.unwrapKey(
        "raw",
        un64(item.key),
        pair.privateKey,
        { name: "RSA-OAEP" },
        { name: "AES-GCM" },
        false,
        ["decrypt"],
      );
      const clear = await crypto.subtle.decrypt(
        {
          name: "AES-GCM",
          iv: un64(item.iv),
          additionalData: new TextEncoder().encode(pid),
        },
        key,
        un64(item.cipher),
      );
      item.text = new TextDecoder().decode(clear);
    } catch {
      item.text = "Ce navigateur ne peut pas déchiffrer ce document.";
    }
  }
  return info;
}
async function sendDocument(text) {
  const { pid, vault } = state,
    key = await crypto.subtle.generateKey(
      { name: "AES-GCM", length: 256 },
      true,
      ["encrypt"],
    );
  const iv = crypto.getRandomValues(new Uint8Array(12)),
    content = new TextEncoder().encode(text.trim());
  if (!content.length || content.length > 7500)
    throw new Error("Document vide ou trop long.");
  const cipher = await crypto.subtle.encrypt(
    { name: "AES-GCM", iv, additionalData: new TextEncoder().encode(pid) },
    key,
    content,
  );
  const keys = {};
  for (const member of vault.members) {
    const pub = await crypto.subtle.importKey(
      "jwk",
      vault.keys[member],
      { name: "RSA-OAEP", hash: "SHA-256" },
      false,
      ["wrapKey"],
    );
    keys[member] = binary64(
      await crypto.subtle.wrapKey("raw", key, pub, { name: "RSA-OAEP" }),
    );
  }
  await api("patients/" + pid + "/documents", {
    iv: binary64(iv),
    cipher: binary64(cipher),
    keys,
  });
}
function vaultView() {
  const v = state.vault,
    ready = v.members.every((m) => v.keys[m]);
  return `<article class="card">${cardHead("Documents chiffrés")}<p>Le contenu est chiffré dans ce navigateur pour le patient et le praticien affecté.</p>${ready ? `<form id="document"><label class="field">Texte à partager<textarea name="text" required maxlength="2000" placeholder="Document fictif destiné au dossier"></textarea></label><button class="button">Chiffrer et partager</button></form>` : `<p class="source gap">Le second destinataire doit ouvrir une fois l’onglet Documents avec son profil pour enregistrer sa clé publique.</p>`}<div class="gap">${v.items.map((i) => `<div class="source"><strong>${i.sender === state.ws.user.id ? "Envoyé" : "Reçu"} · ${dt(i.created)}</strong><p class="answer">${safe(i.text)}</p></div>`).join("") || empty("Aucun document partagé.")}</div></article>`;
}
