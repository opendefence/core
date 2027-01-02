import * as pkijs from "pkijs";
import { certificatesFromPem, toPem } from "./pem";

// check_csr accepts nothing else.
const ALGORITHM: EcKeyGenParams = { name: "ECDSA", namedCurve: "P-256" };

/** A signing key for one request */
export function generateKeyPair(): Promise<CryptoKeyPair> {
  return crypto.subtle.generateKey(ALGORITHM, true, ["sign", "verify"]);
}

export function exportPrivateKey(key: CryptoKey): Promise<ArrayBuffer> {
  return crypto.subtle.exportKey("pkcs8", key);
}

/** Whether the leaf of the chain is for this key. */
export async function isForKey(
  chainPem: string,
  key: CryptoKey,
): Promise<boolean> {
  const leaf = pkijs.Certificate.fromBER(certificatesFromPem(chainPem)[0]);
  const issued = leaf.subjectPublicKeyInfo.toSchema().toBER(false);
  const own = await crypto.subtle.exportKey("spki", key);
  return toPem("PUBLIC KEY", issued) === toPem("PUBLIC KEY", own);
}
