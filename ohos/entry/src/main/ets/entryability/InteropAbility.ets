import { AbilityConstant, Want } from '@kit.AbilityKit';
import { FlutterEngine } from '@ohos/flutter_ohos';
import EntryAbility from './EntryAbility';
import {
  createInteropReceiverHost, InteropReceiverHost, ReceiverParameters, ReceiverParameterScalar,
  ReceiverParameterValue, ReceiverWantEnvelope,
} from '../interop/shared/core/index';
import { JsonReceiverBridge } from '../interop/JsonReceiverBridge';
import { createJsonReceiverPorts } from '../interop/JsonReceiverPorts';

/** The exported foreground receiver uses the existing JSON window and plugins. */
export default class InteropAbility extends EntryAbility {
  private readonly receiverBridge = new JsonReceiverBridge();
  private receiver: InteropReceiverHost | null = null;

  onCreate(want: Want, launchParam: AbilityConstant.LaunchParam): void {
    // Construction has no identity, capability, URI, grant or clock side effects.
    this.receiver = createInteropReceiverHost(createJsonReceiverPorts(this.context, this.receiverBridge));
    super.onCreate(want, launchParam);
    const envelope = receiverEnvelope(want);
    if (envelope !== null) {
      this.receiver.onColdStart(envelope).catch(() => { /* No uncorrelated reply. */ });
    }
  }

  onNewWant(want: Want, launchParam: AbilityConstant.LaunchParam): void {
    super.onNewWant(want, launchParam);
    const envelope = receiverEnvelope(want);
    const receiver = this.receiver;
    if (envelope !== null && receiver !== null) {
      receiver.onWarmWant(envelope).catch(() => { /* Core owns authenticated rejection. */ });
    }
  }

  configureFlutterEngine(engine: FlutterEngine): void {
    // EntryAbility retains its picker, share, offline platform handlers and UI.
    super.configureFlutterEngine(engine);
    this.receiverBridge.attach(engine, async (): Promise<void> => {
      const receiver = this.receiver;
      if (receiver !== null) await receiver.onReady();
    });
  }

  async onDestroy(): Promise<void> {
    const receiver = this.receiver;
    if (receiver !== null) await receiver.dispose();
    await super.onDestroy();
  }
}

function receiverEnvelope(want: Want): ReceiverWantEnvelope | null {
  const raw = want.parameters;
  const parameters = new Map<string, ReceiverParameterValue>();
  if (raw !== undefined) {
    for (const key of Object.keys(raw)) {
      const value = raw[key];
      if (value === null || typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') {
        parameters.set(key, value as ReceiverParameterScalar);
      } else if (Array.isArray(value)) {
        const values: ReceiverParameterScalar[] = [];
        const items = value as Object[];
        for (const item of items) {
          if (item !== null && typeof item !== 'string' && typeof item !== 'number' && typeof item !== 'boolean') return null;
          values.push(item as ReceiverParameterScalar);
        }
        parameters.set(key, values);
      } else return null;
    }
  }
  // Preserve the actual system-populated caller fields and native scalar types.
  // Core authenticates them before any pending session or OS port is touched.
  const result: ReceiverWantEnvelope = { parameters: parameters as ReceiverParameters,
    uri: want.uri === '' ? undefined : want.uri, flags: want.flags, type: want.type };
  return result;
}
