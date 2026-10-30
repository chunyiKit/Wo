const {pluginContext}=require('../../utils/plugin-context');
const {request,upload}=require('../../utils/request');
const {snapshot,staleSessionError}=require('../../utils/session');
const UNITS=[{value:'none',label:'仅一次'},{value:'day',label:'每 N 天'},{value:'week',label:'每 N 周'},{value:'month',label:'每 N 月'},{value:'year',label:'每 N 年'}];
function context(q){const scope=snapshot(),ctx=pluginContext(q,'pet'),prefix='/families/'+encodeURIComponent(ctx.familyId)+'/pets';
 ctx.core=(path='',method='GET',data)=>ctx.active()?request({sessionScope:scope,url:prefix+path,method,data}):Promise.reject(staleSessionError());
 ctx.photo=(id,filePath)=>ctx.active()?upload({sessionScope:scope,url:prefix+'/'+encodeURIComponent(id)+'/photo',filePath}):Promise.reject(staleSessionError());return ctx;}
function today(){const d=new Date(Date.now()+8*3600000);return d.getUTCFullYear()+'-'+String(d.getUTCMonth()+1).padStart(2,'0')+'-'+String(d.getUTCDate()).padStart(2,'0');}
function validDate(v){if(!/^\d{4}-\d{2}-\d{2}$/.test(v || ''))return false;const p=v.split('-').map(Number),d=new Date(Date.UTC(p[0],p[1]-1,p[2]));return d.getUTCFullYear()===p[0] && d.getUTCMonth()===p[1]-1 && d.getUTCDate()===p[2];}
const dateLabel=(v)=>v?v.replace(/-/g,'/'):'未设置';
function weight(v){const t=String(v).trim();if(!/^\d{1,4}(?:\.\d{1,3})?$/.test(t) || Number(t)<=0 || Number(t)>1000)return null;return t;}
const kg=(v)=>v==null?'':String(v).replace(/(\.\d*?)0+$/,'$1').replace(/\.$/,'')+' kg';
function plan(row){return {...row,dateLabel:dateLabel(row.next_due_date),dueLabel:!row.active?'已停用':row.days_until==null?'未设置日期':row.days_until<0?'逾期 '+(-row.days_until)+' 天':row.days_until===0?'今天到期':row.days_until+' 天后',cycle:row.recurrence_unit==='none'?'仅一次':(UNITS.find((u)=>u.value===row.recurrence_unit)?.label || '').replace('N',String(row.recurrence_interval)),weight:row.data_kind==='weight'};}
function pet(row,old){return {...row,photo:old && row.photo_url===old.photo_url?old.photo:'',details:[row.breed,row.species].filter(Boolean).join(' · '),birthdayLabel:dateLabel(row.birthday),arrivalLabel:dateLabel(row.arrival_date)};}
function record(row,old){return {...row,avatar:old && row.creator_avatar_url===old.creator_avatar_url?old.avatar:'',dateLabel:dateLabel(row.occurred_on),weightLabel:kg(row.weight_kg),attachments:(row.attachments || []).map((a)=>({...a,image:a.content_type.startsWith('image/'),file:''}))};}
async function images(ctx,rows,active,render){let i=0;async function worker(){while(active() && i<rows.length){const r=rows[i++];if(!r.url || r.file)continue;try{const f=await ctx.image(r.url);if(active() && f){r.file=f;render();}}catch(e){/* 图片失败保持原位与 emoji。 */}}}await Promise.all([worker(),worker(),worker(),worker()]);}
function go(ctx,page,values={}){if(!ctx.active())return;const query=Object.keys(values).filter((k)=>values[k]!=null).map((k)=>encodeURIComponent(k)+'='+encodeURIComponent(values[k])).join('&');wx.navigateTo({url:'/package-pet/pages/'+page+'/'+page+'?familyId='+encodeURIComponent(ctx.familyId)+(query?'&'+query:''),fail(){wx.showToast({title:'打开失败，请重试',icon:'none'});}});}
function back(ctx,page='list',petId){if(!ctx.active())return;wx.navigateBack({fail(){if(ctx.active())wx.redirectTo({url:'/package-pet/pages/'+page+'/'+page+'?familyId='+encodeURIComponent(ctx.familyId)+(petId?'&petId='+encodeURIComponent(petId):'')});}});}
function choosePhoto(){return new Promise((resolve,reject)=>wx.chooseMedia({count:1,mediaType:['image'],sourceType:['album'],sizeType:['compressed'],success(r){const f=r.tempFiles && r.tempFiles[0];if(!f)return resolve(null);if(f.size>20*1024*1024)return reject(new Error('照片不能超过 20 MB'));resolve(f.tempFilePath);},fail(e){if(/cancel/.test(e.errMsg || ''))resolve(null);else reject(new Error('选择照片失败，请检查相册权限'));}}));}
module.exports={context,UNITS,today,validDate,dateLabel,weight,kg,plan,pet,record,images,go,back,choosePhoto};
