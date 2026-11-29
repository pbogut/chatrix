// Independent Matrix client for the SAS interoperability test; runs only against the fixture.
import { createClient } from "matrix-js-sdk";
import { VerificationPhase } from "matrix-js-sdk/lib/crypto-api/verification.js";
import { logger } from "matrix-js-sdk/lib/logger.js";
import { once } from "node:events";
import { readFile, writeFile } from "node:fs/promises";
import { setTimeout as delay } from "node:timers/promises";

const [server, otherDevice, directory, initiator] = process.argv.slice(2);
if (new URL(server).hostname !== "127.0.0.1") throw Error("expected disposable local server");
const deadline = setTimeout(() => { console.error("Verification peer timed out"); process.exit(1); }, 75000);
logger.setLevel("error");
const response = await fetch(server + "/_matrix/client/v3/login", {
  method: "POST", headers: { "Content-Type": "application/json" },
  body: JSON.stringify({type:"m.login.password", identifier:{type:"m.id.user",user:"alice"}, password:"chatrix-test-password"}),
});
if (!response.ok) throw Error(`Peer login failed (${response.status})`);
const {user_id, device_id, access_token} = await response.json();
const client = createClient({ baseUrl:server, userId:user_id, deviceId:device_id, accessToken:access_token,
  verificationMethods:["m.sas.v1"] });
await client.initRustCrypto({useIndexedDB:false});
const incoming = once(client, "crypto.verificationRequestReceived");
const synced = once(client, "sync");
await client.startClient({initialSyncLimit:5});
await synced;
const crypto = client.getCrypto();
await crypto.getUserDeviceInfo([user_id], true);
await writeFile(directory + "/peer-device", device_id);
let verifier;
if (initiator === "peer") {
  // As on a real second device, wait until the first device has seen our device keys.
  while (!(await readFile(directory + "/discovered", "utf8").catch(() => ""))) await delay(50);
  const request = await crypto.requestDeviceVerification(user_id, otherDevice);
  while (request.phase !== VerificationPhase.Ready) {
    if (request.phase === VerificationPhase.Cancelled) throw Error(request.cancellationCode);
    await once(request, "change");
  }
  verifier = await request.startVerification("m.sas.v1");
} else {
  const [request] = await incoming;
  if (request.otherDeviceId !== otherDevice) throw Error("Unexpected verification device");
  await request.accept();
  while (!request.verifier) {
    if (request.phase === VerificationPhase.Cancelled) throw Error(request.cancellationCode);
    await once(request, "change");
  }
  verifier = request.verifier;
}
const sasReady = once(verifier, "show_sas");
const finished = verifier.verify();
const sas = verifier.getShowSasCallbacks() ?? (await sasReady)[0];
await writeFile(directory + "/peer-sas", JSON.stringify(sas.sas.decimal));
while (!(await readFile(directory + "/match", "utf8").catch(() => ""))) await delay(50);
await sas.confirm();
await finished;
await client.logout();
client.stopClient();
clearTimeout(deadline);
console.log(`PASS: ${initiator} initiated verification; matrix-js-sdk and Chatrix confirmed matching SAS`);
process.exit(0);
