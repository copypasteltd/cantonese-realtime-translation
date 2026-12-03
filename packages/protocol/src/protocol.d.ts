export interface AudioFrame { epoch:number; seq:bigint|string; ptsSamples:bigint|string; samples:Int16Array }
export declare const HEADER_BYTES:40;
export declare const SAMPLE_RATE:16000;
export declare const MAX_SAMPLES:3200;
export declare function encodeAudioFrame(input:AudioFrame):ArrayBuffer;
export declare function decodeAudioFrame(input:ArrayBuffer|ArrayBufferView):AudioFrame & {sampleCount:number};
export declare function streamUrl(base:string,path?:string):string;
export declare function validateSourceType(value:string):"mic"|"tab"|"system";
export declare class ProtocolError extends Error {code:string}
