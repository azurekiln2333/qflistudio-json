import { FlutterEngine, MethodCall, MethodChannel, MethodResult } from '@ohos/flutter_ohos';
import {
  ReceiverArchiveEntry, ReceiverArchiveKind, ReceiverArtifact, ReceiverArtifactAbi,
  ReceiverArtifactRunMode, ReceiverExecutionContext, ReceiverPreparationControl,
  ReceiverRequest, ReceiverRuntimeBinding, ReceiverRuntimeHandle, ReceiverRuntimeOutcome,
  ReceiverRuntimeReason, ReceiverStopOutcome, ReceiverStopReason, validateRelativePath,
} from './shared/core/index';

const CHANNEL = 'qfli_json/ohos_toolchain_receiver';

export class JsonReceiverBridge {
  private channel: MethodChannel | null = null;

  attach(engine: FlutterEngine, onReady: () => Promise<void>): void {
    const channel = new MethodChannel(engine.dartExecutor.getBinaryMessenger(), CHANNEL);
    this.channel = channel;
    channel.setMethodCallHandler({
      onMethodCall: (call: MethodCall, result: MethodResult): void => {
        if (call.method !== 'ready') { result.notImplemented(); return; }
        onReady().then(() => result.success(null), () => {
          result.error('RECEIVER_NOT_READY', 'JSON receiver is unavailable.', null);
        });
      },
    });
  }

  async inspectArchive(binding: ReceiverRuntimeBinding, bytes: Uint8Array,
    control: ReceiverPreparationControl): Promise<readonly ReceiverArchiveEntry[]> {
    ensurePreparing(control);
    let stopping: Promise<ReceiverStopOutcome> | null = null;
    const unsubscribe = control.onStop(() => {
      stopping = this.cancel(binding);
      stopping.catch(() => { /* The operation reply still awaits actual worker exit. */ });
    });
    try {
      ensurePreparing(control);
      const args = bindingArguments(binding);
      args.set('bytes', bytes);
      const raw = await this.invoke('inspectArchive', args);
      ensurePreparing(control);
      if (!Array.isArray(raw)) throw new Error('payload_integrity');
      const values = raw as Object[];
      if (values.length > 64) throw new Error('payload_integrity');
      const files: ReceiverArchiveEntry[] = [];
      let size = 0;
      const paths = new Set<string>();
      for (const value of values) {
        if (!(value instanceof Map)) throw new Error('payload_integrity');
        const item = value as Map<string, Object>;
        const path = item.get('path');
        const content = item.get('bytes');
        if (typeof path !== 'string' || !validateRelativePath(path) || !(content instanceof Uint8Array)) {
          throw new Error('payload_integrity');
        }
        // The decoded entry budget is 256 KiB in total and 64 entries at
        // most. Each length must be a whole number that still fits it, so a
        // fractional or negative length never consumes budget.
        const length = content.length as number;
        if (!Number.isSafeInteger(length) || length < 0 || length > 262144 - size) {
          throw new Error('payload_too_large');
        }
        // Core materializes one file per entry. Refuse a repeated path and a
        // path that is also a parent directory instead of overwriting or
        // creating a nested file under an entry that already exists.
        for (const previous of paths) {
          if (previous === path || previous.startsWith(`${path}/`) || path.startsWith(`${previous}/`)) {
            throw new Error('payload_integrity');
          }
        }
        paths.add(path);
        size += length;
        const file: ReceiverArchiveEntry = { path, bytes: content, kind: ReceiverArchiveKind.regular };
        files.push(file);
      }
      return files;
    } finally {
      unsubscribe();
      if (stopping !== null) await stopping;
    }
  }

  start(request: ReceiverRequest, context: ReceiverExecutionContext,
    sha256: (bytes: Uint8Array) => string): ReceiverRuntimeHandle {
    // Construction only schedules a continuation. Core receives the synchronous
    // stop handle before Dart starts or artifact publication is attempted.
    return new JsonReceiverRuntime(this, request, context, sha256);
  }

  async execute(binding: ReceiverRuntimeBinding, action: string, bytes: Uint8Array): Promise<Map<string, Object>> {
    const args = bindingArguments(binding);
    args.set('action', action);
    args.set('bytes', bytes);
    const reply = await this.invoke('execute', args);
    if (!(reply instanceof Map)) throw new Error('invalid_worker_reply');
    return reply as Map<string, Object>;
  }

  async cancel(binding: ReceiverRuntimeBinding): Promise<ReceiverStopOutcome> {
    const reply = await this.invoke('cancel', bindingArguments(binding));
    if (!(reply instanceof Map)) throw new Error('invalid_stop_reply');
    const result = reply as Map<string, Object>;
    return { runtimeStopped: result.get('runtimeStopped') === true, resourcesReleased: result.get('resourcesReleased') === true };
  }

  private invoke(method: string, args: Map<string, Object>): Promise<Object | null> {
    const channel = this.channel;
    if (channel === null) return Promise.reject(new Error('receiver_not_ready'));
    return new Promise<Object | null>((resolve, reject) => {
      channel.invokeMethod(method, args, {
        success: (value: Object | null): void => resolve(value),
        error: (_code: string, _message: string, _details: Object | null): void => reject(new Error('worker_failed')),
        notImplemented: (): void => reject(new Error('receiver_not_ready')),
      });
    });
  }
}

class JsonReceiverRuntime implements ReceiverRuntimeHandle {
  readonly completion: Promise<ReceiverRuntimeOutcome>;
  private resolveCompletion: (outcome: ReceiverRuntimeOutcome) => void = () => {};
  private readonly bridge: JsonReceiverBridge;
  private readonly request: ReceiverRequest;
  private readonly context: ReceiverExecutionContext;
  private readonly sha256: (bytes: Uint8Array) => string;
  private stopped = false;
  private launched = false;
  private workerExited = false;
  private finished = false;
  private stopping: Promise<ReceiverStopOutcome> | null = null;
  private readonly operation: Promise<void>;

  constructor(bridge: JsonReceiverBridge, request: ReceiverRequest, context: ReceiverExecutionContext,
    sha256: (bytes: Uint8Array) => string) {
    this.bridge = bridge; this.request = request; this.context = context; this.sha256 = sha256;
    this.completion = new Promise<ReceiverRuntimeOutcome>((resolve) => { this.resolveCompletion = resolve; });
    this.operation = Promise.resolve().then(() => this.launch());
    this.operation.catch(() => this.finish(70, ReceiverRuntimeReason.receiverError, 'JSON receiver failed.'));
  }

  stopAndRelease(_reason: ReceiverStopReason): Promise<ReceiverStopOutcome> {
    this.stopped = true;
    if (this.stopping !== null) return this.stopping;
    // Publish the in-flight handle before a cancel callback can re-enter.
    // An unconfirmed stop retains the launch fence but permits cleanup retries.
    const stopping = Promise.resolve().then(() => this.stop());
    this.stopping = stopping;
    stopping.then((outcome: ReceiverStopOutcome): void => {
      if ((!outcome.runtimeStopped || !outcome.resourcesReleased) && this.stopping === stopping) {
        this.stopping = null;
      }
    }, (): void => {
      if (this.stopping === stopping) this.stopping = null;
    });
    return stopping;
  }

  private async stop(): Promise<ReceiverStopOutcome> {
    let stopped = !this.launched || this.workerExited;
    let released = stopped;
    if (!stopped) {
      try {
        const result = await this.bridge.cancel(this.context.binding);
        stopped = result.runtimeStopped; released = result.resourcesReleased;
      } catch { stopped = false; released = false; }
    }
    // The callback/continuation must also settle before native runtime release.
    if (stopped && released) {
      try { await this.operation; } catch { /* The worker error is terminal data. */ }
    }
    this.finish(70, ReceiverRuntimeReason.receiverError, 'JSON operation stopped.');
    return { runtimeStopped: stopped, resourcesReleased: released };
  }

  private async launch(): Promise<void> {
    if (this.stopped) return;
    if (this.request.action !== 'validate' && this.request.action !== 'format') throw new Error('unsupported_action');
    const source = this.request.files.find(file => file.path === this.request.entry);
    if (source === undefined) throw new Error('missing_entry');
    this.launched = true;
    const reply = await this.bridge.execute(this.context.binding, this.request.action, source.bytes);
    // Dart replies only after the worker exit and receive-port cleanup.
    this.workerExited = true;
    if (this.stopped) return;
    const code = reply.get('exitCode');
    const text = reply.get('text');
    const diagnostics = reply.get('diagnostics');
    const formatted = reply.get('formatted');
    if (typeof code !== 'number' || !Number.isInteger(code) || code < 0 || code > 4 ||
        typeof text !== 'string' || !(diagnostics instanceof Uint8Array) || diagnostics.length > 65536 ||
        (formatted !== undefined && !(formatted instanceof Uint8Array))) throw new Error('invalid_worker_reply');
    const artifacts: ReceiverArtifact[] = [this.artifact('json-diagnostics', 'json-diagnostics.json', 'diagnostics', diagnostics)];
    if (this.request.action === 'format' && code === 0) {
      if (!(formatted instanceof Uint8Array)) throw new Error('missing_formatted_document');
      artifacts.push(this.artifact('formatted-document', 'formatted-document.json', 'formatted-document', formatted));
    } else if (formatted !== undefined) throw new Error('unexpected_formatted_document');
    await this.context.publishArtifacts(artifacts);
    if (this.stopped) return;
    this.finish(code, code === 0 ? ReceiverRuntimeReason.completed : ReceiverRuntimeReason.programExit, text);
  }

  private artifact(id: string, path: string, type: string, bytes: Uint8Array): ReceiverArtifact {
    return { path, bytes, descriptor: { id, path, type, size: bytes.length, sha256: this.sha256(bytes),
      abi: ReceiverArtifactAbi.none, runMode: ReceiverArtifactRunMode.none } };
  }

  private finish(exitCode: number, reason: ReceiverRuntimeReason, text: string): void {
    if (this.finished) return;
    this.finished = true;
    this.resolveCompletion({ exitCode, reason, text, outputTruncated: false });
  }
}

function bindingArguments(binding: ReceiverRuntimeBinding): Map<string, Object> {
  const args = new Map<string, Object>();
  args.set('sessionId', binding.sessionId);
  args.set('sessionToken', binding.sessionToken);
  args.set('generation', binding.generation);
  return args;
}

export function ensurePreparing(control: ReceiverPreparationControl): void {
  if (control.stopReason() !== null) throw new Error('preparation_stopped');
}
