/** Continuous weighted area resampler. Fractional state survives every callback. */
export class StreamingPcm16 {
  constructor(inputRate, targetRate=16000, frameSamples=320) {
    if(!Number.isFinite(inputRate)||inputRate<8000||inputRate>384000||targetRate!==16000)throw new RangeError('Unsupported audio rate');
    if(!Number.isInteger(frameSamples)||frameSamples<1||frameSamples>3200)throw new RangeError('Invalid frame size');
    this.ratio=inputRate/targetRate;this.frameSamples=frameSamples;this.area=0;this.weight=0;this.pending=[];this.total=0;
  }
  push(input) {
    const frames=[];
    for(let i=0;i<input.length;i++){
      const value=Number.isFinite(input[i])?Math.max(-1,Math.min(1,input[i])):0;
      let remaining=1;
      while(remaining>1e-9){
        const amount=Math.min(remaining,this.ratio-this.weight);
        this.area+=value*amount;this.weight+=amount;remaining-=amount;
        if(this.weight>=this.ratio-1e-9){
          const average=this.area/this.ratio;
          this.pending.push(Math.round(average*(average<0?32768:32767)));this.total++;
          this.area=0;this.weight=0;
          if(this.pending.length===this.frameSamples){frames.push(Int16Array.from(this.pending));this.pending=[];}
        }
      }
    }
    return frames;
  }
  flush(){const data=Int16Array.from(this.pending);this.pending=[];return data;}
}
export function pcmRms(samples){if(!samples.length)return 0;let sum=0;for(const x of samples)sum+=(x/32768)**2;return Math.sqrt(sum/samples.length);}
