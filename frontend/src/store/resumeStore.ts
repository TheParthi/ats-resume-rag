// Resumes kept in this browser (IndexedDB), so nothing about them is stored on the server.
// If the browser blocks storage (some private windows), everything still works for the current
// visit and `available` is false so the page can say so.

import { isDocument, type ResumeDocument } from "../resumeModel";

export interface StoredResume {
  id: string;
  label: string;
  doc: ResumeDocument;
  savedAt: string;
}

const DB = "landed";
const STORE = "resumes";
const ACTIVE_KEY = "resume-ai:active-resume";
export const MAX_RESUMES = 10;

let memory: StoredResume[] = []; // used when IndexedDB isn't available
let dbPromise: Promise<IDBDatabase | null> | null = null;

function open(): Promise<IDBDatabase | null> {
  if (!dbPromise) {
    dbPromise = new Promise((resolve) => {
      try {
        const req = indexedDB.open(DB, 1);
        req.onupgradeneeded = () => req.result.createObjectStore(STORE, { keyPath: "id" });
        req.onsuccess = () => resolve(req.result);
        req.onerror = () => resolve(null);
        req.onblocked = () => resolve(null);
      } catch {
        resolve(null);
      }
    });
  }
  return dbPromise;
}

function run<T>(db: IDBDatabase, mode: IDBTransactionMode, fn: (s: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    const tx = db.transaction(STORE, mode);
    const req = fn(tx.objectStore(STORE));
    tx.oncomplete = () => resolve(req.result);
    tx.onerror = () => reject(tx.error ?? new Error("storage error"));
    tx.onabort = () => reject(tx.error ?? new Error("storage full"));
  });
}

export async function available(): Promise<boolean> {
  return (await open()) !== null;
}

export async function listResumes(): Promise<StoredResume[]> {
  const db = await open();
  const all = db ? await run<StoredResume[]>(db, "readonly", (s) => s.getAll()) : memory;
  return all.filter((r) => isDocument(r?.doc)).sort((a, b) => b.savedAt.localeCompare(a.savedAt));
}

/** Throws a readable Error when the browser refuses to store it. */
export async function saveResume(r: StoredResume): Promise<void> {
  const db = await open();
  if (!db) {
    memory = [r, ...memory.filter((m) => m.id !== r.id)];
    return;
  }
  try {
    await run(db, "readwrite", (s) => s.put(r));
  } catch {
    throw new Error("Your browser's storage is full, so this resume can't be saved. Delete an old resume and try again.");
  }
}

export async function deleteResume(id: string): Promise<void> {
  const db = await open();
  memory = memory.filter((m) => m.id !== id);
  if (db) await run(db, "readwrite", (s) => s.delete(id));
}

export function getActiveId(): string | null {
  try {
    return localStorage.getItem(ACTIVE_KEY);
  } catch {
    return null;
  }
}

export function setActiveId(id: string | null): void {
  try {
    if (id) localStorage.setItem(ACTIVE_KEY, id);
    else localStorage.removeItem(ACTIVE_KEY);
  } catch {
    /* not essential */
  }
}

/** Removes everything Landed keeps in this browser: resumes, tracker, saved searches, preferences. */
export async function deleteAllData(): Promise<void> {
  memory = [];
  const db = await open();
  if (db) await run(db, "readwrite", (s) => s.clear());
  for (const store of [localStorage, sessionStorage]) {
    try {
      for (const key of Object.keys(store)) if (key.startsWith("resume-ai:") || key === "reloaded-at") store.removeItem(key);
    } catch {
      /* ignore */
    }
  }
}
