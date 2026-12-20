import { useMutation } from "@tanstack/react-query";
import { api } from "./client";
import { createCsr } from "@/lib/certificate/csr";
import { exportPrivateKey, generateKeyPair } from "@/lib/certificate/keypair";
import { readKeys, writeKeys } from "@/lib/certificate/keystore";
import { createPfx } from "@/lib/certificate/pfx";

const POLL_MS = 1000;
// Giving up is not terminal: the key is stored, so a reload continues.
const ATTEMPTS = 180;

export type CertificateFailure =
  "revoked" | "approvalUsed" | "notIssued" | "failed";

export class CertificateError extends Error {
  reason: CertificateFailure;

  constructor(reason: CertificateFailure) {
    super(reason);
    this.reason = reason;
    this.name = "CertificateError";
  }
}

interface Request {
  userId: string;
  commonName: string;
  uri: string;
  pin: string;
}

export interface Bundle {
  pin: string;
  pfx: ArrayBuffer;
}

function wait(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function submit(csr: string): Promise<void> {
  const { error, response } = await api.POST("/api/v3/certificates/csr", {
    body: { csr },
  });
  if (!error) return;
  if (response.status === 403) throw new CertificateError("revoked");
  // A request waits already, or the approval is spent.
  if (response.status === 409) throw new CertificateError("approvalUsed");
  throw new CertificateError("failed");
}

async function awaitChain(): Promise<string> {
  for (let attempt = 0; attempt < ATTEMPTS; attempt++) {
    const { data, response } = await api.GET("/api/v3/certificates/chain.pem", {
      parseAs: "text",
    });
    if (response.status === 200 && typeof data === "string") return data;
    if (response.status !== 409) throw new CertificateError("failed");
    await wait(POLL_MS);
  }
  throw new CertificateError("notIssued");
}

const sending = new Map<string, Promise<CryptoKeyPair>>();

async function send(
  userId: string,
  commonName: string,
  uri: string,
  mustStore: boolean,
): Promise<CryptoKeyPair> {
  const saved = await readKeys(userId);
  if (saved?.sent) return saved.keys;
  const keys = saved?.keys ?? (await generateKeyPair());
  // Store the key before the request leaves: a signed request with a lost key is useless.
  if (!saved)
    await writeKeys(userId, { keys, sent: false }).catch((error) => {
      if (mustStore) throw error;
    });
  try {
    await submit(await createCsr(keys, commonName, uri));
  } catch (error) {
    // With a stored key, a refusal means that an earlier page sent this request already.
    const repeated =
      error instanceof CertificateError && error.reason === "approvalUsed";
    if (!saved || !repeated) throw error;
  }
  await writeKeys(userId, { keys, sent: true }).catch(() => undefined);
  return keys;
}

/**
 * Make the key pair once and send its signing request once.
 * Safe to call again, also after a reload. With mustStore, nothing is sent
 * unless the key is stored, because the page that sends is not the page that saves.
 */
export function ensureRequest(
  userId: string,
  commonName: string,
  uri: string,
  mustStore = false,
): Promise<CryptoKeyPair> {
  let running = sending.get(userId);
  if (!running) {
    running = send(userId, commonName, uri, mustStore).finally(() =>
      sending.delete(userId),
    );
    sending.set(userId, running);
  }
  return running;
}

/**
 * Request the certificate and bundle it with its key, ready to save.
 */
export function useCertificate() {
  return useMutation({
    mutationFn: async ({
      userId,
      commonName,
      uri,
      pin,
    }: Request): Promise<Bundle> => {
      const keys = await ensureRequest(userId, commonName, uri);
      const chain = await awaitChain();

      const pfx = await createPfx(
        await exportPrivateKey(keys.privateKey),
        chain,
        pin,
      );
      return { pin, pfx };
    },
  });
}
