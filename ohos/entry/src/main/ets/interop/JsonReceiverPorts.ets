import { bundleManager, common, wantConstant } from '@kit.AbilityKit';
import fs from '@ohos.file.fs';
import util from '@ohos.util';
import systemDateTime from '@ohos.systemDateTime';
import cryptoFramework from '@ohos.security.cryptoFramework';
import {
  ReceiverArchiveEntry, ReceiverArtifact, ReceiverExecutionContext, ReceiverFile, ReceiverFiniteInput, ReceiverGrantCreated,
  ReceiverGrantPorts, ReceiverGrantRecord, ReceiverIdentity, ReceiverParameterValue, ReceiverPorts, ReceiverPreparationControl,
  ReceiverProjectStage, ReceiverReply, ReceiverRequest, ReceiverRuntimeBinding, ReceiverRuntimeHandle,
  decodeReceiverCapabilities, validateRelativePath,
} from './shared/core/index';
import { ensurePreparing, JsonReceiverBridge } from './JsonReceiverBridge';

export const JSON_RECEIVER_BUNDLE = 'com.azurekiln.qfli.json';
export const STUDIO_BRIDGE_ACTION = 'action.system.qfli.interop.event';
export const OHOS_GRANT_UNAVAILABLE = 'ohos_uri_grant_lifecycle_unavailable';
const MAX_ARCHIVE_BYTES = 512 * 1024;

export function createJsonReceiverPorts(context: common.UIAbilityContext, bridge: JsonReceiverBridge): ReceiverPorts {
  return {
    receiverBundle: JSON_RECEIVER_BUNDLE,
    studioBridgeAction: STUDIO_BRIDGE_ACTION,
    clock: {
      now: () => systemDateTime.getUptime(systemDateTime.TimeType.STARTUP, false),
      // No accepted boot-epoch/revocation adapter exists yet. Core refuses a
      // retained grant when epoch is null; a restart never resets its deadline.
      epoch: () => null,
      schedule: (delayMs: number, callback: () => void): (() => void) => {
        const timer = setTimeout(callback, delayMs);
        return () => clearTimeout(timer);
      },
    },
    sha256: sha256Bytes,
    readOwnIdentity: async (control?: ReceiverPreparationControl): Promise<ReceiverIdentity> => {
      if (control !== undefined) ensurePreparing(control);
      // Ordinary-app self lookup. Never infer identity from incoming claims or
      // lifecycle IPCSkeleton values, and never request GET_BUNDLE_INFO.
      const info = bundleManager.getBundleInfoForSelfSync(
        bundleManager.BundleFlag.GET_BUNDLE_INFO_WITH_APPLICATION,
      );
      if (control !== undefined) ensurePreparing(control);
      return { bundle: info.name, uid: info.appInfo.uid, token: info.appInfo.accessTokenId,
        version: `${info.versionCode}` };
    },
    readCapabilities: (): string => {
      const bytes = context.resourceManager.getRawFileContentSync('toolchain-capabilities.json');
      if (bytes.length > 65536 || (bytes.length >= 3 && bytes[0] === 0xef && bytes[1] === 0xbb && bytes[2] === 0xbf)) {
        throw new Error('invalid_capabilities_resource');
      }
      const document = util.TextDecoder.create('utf-8', { fatal: true }).decodeToString(bytes);
      const capabilities = decodeReceiverCapabilities(document, sha256Bytes);
      if (capabilities.actions.length !== 0) throw new Error(OHOS_GRANT_UNAVAILABLE);
      return document;
    },
    hasInputReadGrant: (flags: number): boolean =>
      (flags & wantConstant.Flags.FLAG_AUTH_READ_URI_PERMISSION) !== 0,
    createStage: async (_binding: ReceiverRuntimeBinding, control: ReceiverPreparationControl): Promise<ReceiverProjectStage> => {
      // Do not acquire a foreign input grant without an accepted release port.
      // Empty capabilities already prohibit execution; this separate fence
      // prevents an accidental resource edit from enabling incomplete cleanup.
      ensurePreparing(control);
      throw new Error(OHOS_GRANT_UNAVAILABLE);
    },
    startRuntime: (request: ReceiverRequest, execution: ReceiverExecutionContext): ReceiverRuntimeHandle =>
      bridge.start(request, execution, sha256Bytes),
    replyToStudio: (reply: ReceiverReply): Promise<void> => replyToStudio(context, reply),
    grants: new UnavailableJsonGrantPorts(),
  };
}

export function sha256Bytes(bytes: Uint8Array): string {
  const hash = cryptoFramework.createMd('SHA256');
  hash.updateSync({ data: bytes });
  let result = '';
  for (const byte of hash.digestSync().data) result += byte.toString(16).padStart(2, '0');
  return result;
}

async function replyToStudio(context: common.UIAbilityContext, reply: ReceiverReply): Promise<void> {
  const parameters: Record<string, Object> = {};
  reply.parameters.forEach((value: ReceiverParameterValue, key: string): void => {
    if (value === null) throw new Error('invalid_reply');
    parameters[key] = value;
  });
  await context.startAbility({ bundleName: 'com.azurekiln.qflistudio', abilityName: 'InteropBridgeAbility',
    action: STUDIO_BRIDGE_ACTION, parameters });
}

// This adapter cannot create a grant or metadata. It never reports a synthetic
// URI, a successful revoke, or recovered records from nonexistent persistence.
class UnavailableJsonGrantPorts implements ReceiverGrantPorts {
  async create(_binding: ReceiverRuntimeBinding, _files: readonly ReceiverArtifact[],
    _createdAtMs: number, _expiresAtMs: number): Promise<ReceiverGrantCreated> {
    throw new Error(OHOS_GRANT_UNAVAILABLE);
  }
  async persist(_record: ReceiverGrantRecord): Promise<void> { throw new Error(OHOS_GRANT_UNAVAILABLE); }
  async recover(): Promise<readonly ReceiverGrantRecord[]> { return []; }
  async revoke(_record: ReceiverGrantRecord): Promise<void> { throw new Error(OHOS_GRANT_UNAVAILABLE); }
  async deleteOwnedData(_record: ReceiverGrantRecord): Promise<void> { throw new Error(OHOS_GRANT_UNAVAILABLE); }
}

/// Bounded source staging for the future accepted ordinary-app grant port.
/// createJsonReceiverPorts deliberately does not enable this class yet.
/// The release callback must revoke the actual incoming URI grant and confirm it.
export class JsonReceiverProjectStage implements ReceiverProjectStage {
  readonly binding: ReceiverRuntimeBinding;
  readonly projectRoot: string;
  fresh = true;
  private readonly root: string;
  private readonly bridge: JsonReceiverBridge;
  private readonly releaseInputGrant: (uri: string) => Promise<boolean>;
  private inputUri: string | null = null;
  private inputReleased = false;
  private rootDeleted = false;
  private cleanup: Promise<boolean> | null = null;

  private constructor(binding: ReceiverRuntimeBinding, root: string, bridge: JsonReceiverBridge,
    releaseInputGrant: (uri: string) => Promise<boolean>) {
    this.binding = binding; this.root = root; this.projectRoot = `${root}/project`;
    this.bridge = bridge; this.releaseInputGrant = releaseInputGrant;
  }

  static async create(context: common.UIAbilityContext, binding: ReceiverRuntimeBinding, bridge: JsonReceiverBridge,
    control: ReceiverPreparationControl, releaseInputGrant: (uri: string) => Promise<boolean>): Promise<JsonReceiverProjectStage> {
    ensurePreparing(control);
    const root = await fs.mkdtemp(`${context.cacheDir}/qfli-json-receiver-XXXXXX`);
    const stage = new JsonReceiverProjectStage(binding, root, bridge, releaseInputGrant);
    try {
      ensurePreparing(control);
      await fs.mkdir(stage.projectRoot);
      ensurePreparing(control);
      return stage;
    } catch {
      // No input grant has been acquired. Await deletion of this exact owned
      // allocation before rejecting; never race cancellation against I/O.
      let released = false;
      try { released = await stage.release(); } catch { /* Return ownership to Core below. */ }
      if (!released) { stage.fresh = false; return stage; }
      throw new Error('stage_creation_failed');
    }
  }

  async readArchive(uri: string, flags: number, control: ReceiverPreparationControl): Promise<readonly ReceiverArchiveEntry[]> {
    ensurePreparing(control);
    if (this.inputUri !== null || (flags & wantConstant.Flags.FLAG_AUTH_READ_URI_PERMISSION) === 0 ||
        !/^(file|content):\/\//.test(uri)) throw new Error('invalid_input_grant');
    this.inputUri = uri;
    const file = await fs.open(uri, fs.OpenMode.READ_ONLY);
    let bytes: Uint8Array;
    try {
      const stat = await fs.stat(file.fd);
      if (stat.size > MAX_ARCHIVE_BYTES) throw new Error('payload_too_large');
      const output = new Uint8Array(MAX_ARCHIVE_BYTES + 1);
      let length = 0;
      while (length < output.length) {
        ensurePreparing(control);
        const chunk = new Uint8Array(Math.min(65536, output.length - length));
        const count = await fs.read(file.fd, chunk.buffer, { length: chunk.length });
        if (count === 0) break;
        output.set(chunk.subarray(0, count), length);
        length += count;
      }
      if (length > MAX_ARCHIVE_BYTES) throw new Error('payload_too_large');
      bytes = output.slice(0, length);
    } finally { await fs.close(file.fd); }
    ensurePreparing(control);
    await writeOwnedFile(`${this.root}/payload.zip`, bytes, control);
    return this.bridge.inspectArchive(this.binding, bytes, control);
  }

  async materialize(files: readonly ReceiverFile[],
    control: ReceiverPreparationControl): Promise<void> {
    for (const file of files) {
      ensurePreparing(control);
      if (!validateRelativePath(file.path)) throw new Error('invalid_path');
      const slash = file.path.lastIndexOf('/');
      if (slash >= 0) await fs.mkdir(`${this.projectRoot}/${file.path.slice(0, slash)}`, true);
      await writeOwnedFile(`${this.projectRoot}/${file.path}`, file.bytes, control);
    }
    ensurePreparing(control);
  }

  async prepareInput(input: ReceiverFiniteInput, control: ReceiverPreparationControl): Promise<void> {
    ensurePreparing(control);
    // JSON advertises stdinPolicy=none. Never consult process stdin or input.txt.
    if (input.stdinPresent || input.bytes.length !== 0 || input.policy !== 'none' || !input.eof ||
        input.overlay !== 'none' || input.fallback !== 'eof') throw new Error('unsupported_stdin');
  }

  async release(): Promise<boolean> {
    if (this.cleanup === null) this.cleanup = this.releaseOwned();
    const current = this.cleanup;
    let released = false;
    try { released = await current; return released; } finally {
      if (!released && this.cleanup === current) this.cleanup = null;
    }
  }

  private async releaseOwned(): Promise<boolean> {
    if (!this.inputReleased) {
      if (this.inputUri !== null && !await this.releaseInputGrant(this.inputUri)) return false;
      this.inputReleased = true;
    }
    if (!this.rootDeleted) { await fs.rmdir(this.root); this.rootDeleted = true; }
    return true;
  }
}

async function writeOwnedFile(path: string, bytes: Uint8Array, control: ReceiverPreparationControl): Promise<void> {
  ensurePreparing(control);
  const file = await fs.open(path, fs.OpenMode.CREATE | fs.OpenMode.WRITE_ONLY | fs.OpenMode.TRUNC);
  try {
    let written = 0;
    while (written < bytes.length) {
      ensurePreparing(control);
      const remaining = bytes.slice(written);
      const count = await fs.write(file.fd, remaining.buffer, { length: remaining.length });
      if (count <= 0) throw new Error('stage_write_failed');
      written += count;
    }
  } finally { await fs.close(file.fd); }
  ensurePreparing(control);
}
