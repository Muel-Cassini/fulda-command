/** Display-only padding of transparent Terrarium texels. Never rule elevation.
 * Original opaque source texels are untouched. A multi-source four-neighbour
 * flood extends their RGB to the NoData margin so the GPU cannot decode alpha=0
 * RGB=0 as a -32768 m cliff. The margin remains behind the coverage mask.
 */
export function fillDemMargin(data,width,height,fallbackM=300){
 const count=width*height;if(data.length!==count*4)throw new Error('DEM pixel shape mismatch');
 const owner=new Int32Array(count);owner.fill(-1);const queue=new Int32Array(count);let head=0,tail=0;
 for(let i=0;i<count;i++)if(data[i*4+3]){owner[i]=i;queue[tail++]=i;}
 const original=tail;
 if(!original){
  const h=Math.max(0,Math.min(65535,fallbackM+32768)),r=Math.floor(h/256),g=Math.floor(h%256),b=Math.round((h-Math.floor(h))*256);
  for(let i=0;i<count;i++)data.set([r,g,b,255],i*4);
  return {original:0,filled:count,all_nodata:true};
 }
 while(head<tail){
  const i=queue[head++],x=i%width,y=Math.floor(i/width);
  for(const n of [x?i-1:-1,x+1<width?i+1:-1,y?i-width:-1,y+1<height?i+width:-1])if(n>=0&&owner[n]<0){owner[n]=owner[i];queue[tail++]=n;}
 }
 for(let i=0;i<count;i++)if(!data[i*4+3]){const p=owner[i]*4;data[i*4]=data[p];data[i*4+1]=data[p+1];data[i*4+2]=data[p+2];data[i*4+3]=255;}
 return {original,filled:count-original,all_nodata:false};
}
