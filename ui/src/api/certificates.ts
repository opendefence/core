import { useMutation } from "@tanstack/react-query";
import { api } from "./client";
import { createCsr } from "@/lib/certificate/csr";
import {
  exportPrivateKey,
  generateKeyPair,
  isForKey,
} from "@/lib/certificate/keypair";
import { createPfx } from "@/lib/certificate/pfx";

const POLL_MS = 1000;
// Giving up is terminal: the key is lost.
const ATTEMPTS = 180;

export type CertificateFailure =
  "revoked" | "rejected" | "notIssued" | "failed";

export class CertificateError extends Error {
  reason: CertificateFailure;

  constructor(reason: CertificateFailure) {
    super(reason);
    this.reason = reason;
    this.name = "CertificateError";
  }
}

interface Request {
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

/** Send the CSR and return the name of its certificate. */
async function submit(csr: string): Promise<string> {
  const { data, response } = await api.POST("/api/v3/certificates/csr", {
    body: { csr },
  });
  if (data) return data.name;
  if (response.status === 403) throw new CertificateError("revoked");
  throw new CertificateError("failed");
}

async function awaitChain(name: string): Promise<string> {
  for (let attempt = 0; attempt < ATTEMPTS; attempt++) {
    const { data, response } = await api.GET(
      "/api/v3/certificates/{name}/chain.pem",
      {
        params: { path: { name } },
        parseAs: "text",
      },
    );
    if (response.status === 200 && typeof data === "string") return data;
    if (response.status === 404) throw new CertificateError("rejected");
    if (response.status !== 409) throw new CertificateError("failed");
    await wait(POLL_MS);
  }
  throw new CertificateError("notIssued");
}

/**
 * Request the certificate and bundle it with its key, ready to save.
 */
export function useCertificate() {
  return useMutation({
    mutationFn: async ({ commonName, uri, pin }: Request): Promise<Bundle> => {
      const keys = await generateKeyPair();
      const name = await submit(await createCsr(keys, commonName, uri));
      const chain = await awaitChain(name);
      // Another device can get the name of a rejected request
      if (!(await isForKey(chain, keys.publicKey)))
        throw new CertificateError("rejected");

      const pfx = await createPfx(
        await exportPrivateKey(keys.privateKey),
        chain,
        pin,
      );
      return { pin, pfx };
    },
  });
}
