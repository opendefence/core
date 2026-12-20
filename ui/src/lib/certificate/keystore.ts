// The private key waits here from enrollment until the certificate is saved.
// A CryptoKey goes into IndexedDB as it is: it is never written out as text.
const DATABASE = "opendefence";
const STORE = "certificate-keys";

export interface StoredKeys {
  keys: CryptoKeyPair;
  /** Whether the API has the signing request of these keys. */
  sent: boolean;
}

function open(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DATABASE, 1);
    request.onupgradeneeded = () => request.result.createObjectStore(STORE);
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

async function run<T>(
  mode: IDBTransactionMode,
  action: (store: IDBObjectStore) => IDBRequest<T>,
): Promise<T> {
  const database = await open();
  try {
    return await new Promise<T>((resolve, reject) => {
      const request = action(
        database.transaction(STORE, mode).objectStore(STORE),
      );
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
  } finally {
    database.close();
  }
}

/** The stored keys of this user, or undefined. Blocked storage reads as empty. */
export function readKeys(userId: string): Promise<StoredKeys | undefined> {
  return run<StoredKeys | undefined>("readonly", (store) =>
    store.get(userId),
  ).catch(() => undefined);
}

export async function writeKeys(
  userId: string,
  entry: StoredKeys,
): Promise<void> {
  await run("readwrite", (store) => store.put(entry, userId));
}

/** Drop the keys once the certificate is saved, or the enrollment is over. */
export function clearKeys(userId: string): Promise<void> {
  return run("readwrite", (store) => store.delete(userId)).then(
    () => undefined,
    () => undefined,
  );
}
