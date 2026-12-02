import fs from 'node:fs/promises';
import {fileURLToPath} from 'node:url';
import {Workbook, SpreadsheetFile} from '@oai/artifact-tool';

const out=fileURLToPath(new URL('../outputs/case_index_20261202/',import.meta.url));
const rows=JSON.parse(await fs.readFile(out+'workbook_rows.json','utf8'));
const manifest=JSON.parse(await fs.readFile(out+'manifest.json','utf8'));
const wb=Workbook.create();
const index=wb.worksheets.add('帖子索引');
const overview=wb.worksheets.add('数据概况');
const codebook=wb.worksheets.add('字段说明');
const flags={missing_body:'正文缺失',missing_title:'标题缺失',missing_post_id:'帖子ID缺失',top10_window_full:'回帖达到导出上限',multiple_age_mentions:'多个年龄提及',multiple_sex_mentions:'多个性别提及',no_rule_age_mention:'年龄规则未命中',no_rule_sex_mention:'性别规则未命中',case_status_requires_review:'病例属性待核对',possible_image_dependency:'可能依赖图片',image_markup_present:'含图片标记',image_only_body:'正文仅图片标记',duplicate_body:'正文及图片引用重复',possible_identifier_requires_review:'可能含身份信息',reply_id_without_text:'回帖内容缺失',reply_text_without_id:'回帖ID缺失'};
const literal=v=>typeof v==='string'&&v.startsWith('=')?"'"+v:v;
const header=['索引ID','帖子ID','帖子标题','发帖时间','年龄提及','性别提及','主诉或正文开头摘录','症状词提及','时长提及','病史相关摘录','检查相关摘录','诊断相关表述','治疗相关表述','转归相关表述','导出回帖数','图片标记数','数据核对标记','原表行号'];
function col(n){let s='';for(;n;n=Math.floor((n-1)/26))s=String.fromCharCode(65+(n-1)%26)+s;return s;}
function setup(sh,title,lastCol,lastRow){
  sh.showGridLines=false;
  const used=sh.getRange(`B2:${lastCol}${lastRow}`);
  used.format={font:{name:'Helvetica Neue',size:10,color:'#20252B'},verticalAlignment:'center',horizontalAlignment:'left',wrapText:true};
  sh.getRange(`B2:${lastCol}2`).format.borders={bottom:{style:'thin',color:'#C6D4DC'}};
  sh.getRange('B2').values=[[title]];sh.getRange('B2').format.font={name:'Helvetica Neue',size:14,bold:true,color:'#233B50'};
  sh.getRange('B2').format.wrapText=false;
  sh.getRange('B3').values=[[sh.name]];sh.getRange('B3').format.font={size:10,color:'#5C6570'};
  sh.getRange(`A1:A${lastRow}`).format.columnWidth=2.83203125;
  sh.getRange(`B6:${lastCol}6`).format={fill:'#F2F2F2',font:{name:'Helvetica Neue',size:10,bold:true,color:'#233B50'},horizontalAlignment:'center',rowHeight:28};
}
const end=rows.length+6;
setup(index,'病例帖子检索索引 v1','S',end);
index.getRange('B5').values=[['正文与回帖分离。提及项未核定患者归属；完整证据见机器索引。']];
index.getRange('B5').format.wrapText=false;
index.getRange('B6:S6').values=[header];
const widths=[24,15,44,23,22,18,76,48,40,64,64,64,64,64,15,15,52,14];
widths.forEach((w,i)=>{index.getRange(`${col(i+2)}2:${col(i+2)}${end}`).format.columnWidth=w;});
for(let i=0;i<rows.length;i+=1000){
  const batch=rows.slice(i,i+1000).map(r=>r.map((v,j)=>{
    if(j===3&&v) return new Date(v.replace(' ','T')+'Z');
    if(j===16) return v.split(' / ').map(f=>flags[f]||f).join(' / ');
    if(typeof v==='string'&&j>=2&&j<=13){
      const compact=v.replace(/\s+/g,' ').trim();
      const limit=j===2?120:j===6?220:180;
      return literal(compact.length>limit?compact.slice(0,limit)+'…':compact);
    }
    return literal(v);
  }));
  index.getRange(`B${i+7}:S${i+6+batch.length}`).values=batch;
  if(i%5000===0) console.log(JSON.stringify({workbookRows:i+batch.length}));
}
index.getRange(`B7:S${end}`).format.rowHeight=100;
index.getRange(`E7:E${end}`).setNumberFormat('yyyy-mm-dd hh:mm:ss');
index.getRange(`P7:Q${end}`).setNumberFormat('0');index.getRange(`S7:S${end}`).setNumberFormat('0');
index.getRange(`P7:Q${end}`).format.horizontalAlignment='right';index.getRange(`S7:S${end}`).format.horizontalAlignment='right';
index.getRange(`B7:C${end}`).setNumberFormat('@');
const table=index.tables.add(`B6:S${end}`,true,'PostIndex');table.style='TableStyleLight1';table.showBandedRows=false;table.showFilterButton=true;
index.freezePanes.freezeRows(6);index.freezePanes.freezeColumns(4);

const summary=[
 ['帖子总数',null,'每个非空数据行保留一个索引'],
 ['导出回帖总数',null,'回帖槽位有ID或内容即计入'],
 ['图片标记总数',null,'包含图标等标记，不等于临床影像数量'],
 ['正文缺失帖子',manifest.quality_flags.missing_body||0,'保留帖子及其回帖'],
 ['正文仅图片标记',manifest.quality_flags.image_only_body||0,'未进行图像读取或OCR'],
 ['回帖达到10条的帖子',manifest.quality_flags.top10_window_full||0,'不能据此判断是否保留了结局'],
 ['年龄规则未命中帖子',manifest.quality_flags.no_rule_age_mention||0,'不能解释为原帖一定没有年龄'],
 ['性别规则未命中帖子',manifest.quality_flags.no_rule_sex_mention||0,'不能解释为原帖一定没有性别'],
 ['正文及图片引用重复',manifest.quality_flags.duplicate_body||0,'未删除记录，需复核是否同一病例'],
 ['原文证据条数',manifest.counts.features,'均包含来源片段和字符位置'],
 ['检索分块数',manifest.counts.chunks,'正文与各回帖分别分块'],
 ['带过期时间参数的图片',manifest.counts.images_with_expiry_parameter||0,'未联网验证可访问性'],
 ['过期参数早于2026-12-02的图片',manifest.counts.images_expiry_before_20261202_cst||0,'仅解析URL参数，未联网验证'],
 ['最早发帖时间',manifest.source_time_range[0],'附件中的发帖时间'],
 ['最新发帖时间',manifest.source_time_range[1],'不代表帖子最近更新时间'],
 ['索引方法','原文摘录与规则提取','未进行模型语义抽取、向量化或临床审核'],
 ['原始来源',manifest.source_file.split('/').at(-1),'Sheet1；按原表行号追溯'],
];
setup(overview,'全量索引数据概况','D',summary.length+6);
overview.getRange('B6:D6').values=[['指标','结果','统计口径']];overview.getRange(`B7:D${summary.length+6}`).values=summary;
overview.getRange('C7').formulas=[[`=COUNTA('帖子索引'!B7:B${end})`]];
overview.getRange('C8').formulas=[[`=SUM('帖子索引'!P7:P${end})`]];
overview.getRange('C9').formulas=[[`=SUM('帖子索引'!Q7:Q${end})`]];
overview.getRange(`B7:D${summary.length+6}`).format.rowHeight=28;
overview.getRange('B2:B30').format.columnWidth=44;overview.getRange('C2:C30').format.columnWidth=28;overview.getRange('D2:D30').format.columnWidth=75;
overview.getRange('C7:C19').format.horizontalAlignment='right';overview.getRange('C7:C19').setNumberFormat('#,##0');

const definitions=[
 ['索引ID / 帖子ID','post_key / post_id','post_key为稳定关联键；帖子ID按文本保存。'],
 ['来源定位','source','保存源文件SHA256、工作表和原表行号。'],
 ['主诉或正文开头摘录','chief_complaint_excerpt / presentation_excerpt','有“主诉”标记时摘录所在句；否则摘录正文开头，不推断主诉。'],
 ['年龄 / 性别提及','age_mentions / sex_mentions','规则识别正文提及，可能是既往年龄、家属或其他患者，尚未核定归属。'],
 ['症状词提及','symptom_mentions','有限词表命中，含否定、疑问或假设语境；用于召回，不能直接当阳性症状。'],
 ['时长提及','duration_mention','可能指病程、治疗时长、复查间隔等，未核定事件归属。'],
 ['检查 / 诊断 / 治疗 / 转归表述','examination / diagnosis_expression / treatment_expression / outcome_expression','按线索词摘录原句，不等同于确诊、实际治疗或最终结局。'],
 ['回帖','reply_unattributed','保留导出的最多10条；无作者和时间，不自动判为楼主补充，不按回帖槽位重建时间线。'],
 ['引用证据','segment_id + start + end + quote','位置基于清洗后片段，按Unicode字符计数，左闭右开；原始HTML另存档。'],
 ['检索分块','chunks','每块最多900字符，重叠120字符；不混合正文与不同回帖。'],
 ['全文检索','search_fts','中文二字组合与英文/数字分词；默认先检索标题、正文。可另检索回帖。'],
 ['图片','images / image_markup_count','保存图片引用和alt，正文以[图片附件]占位；未下载、OCR或解读。'],
 ['重复标记','duplicate_body_of','按清洗后正文及去查询参数的图片路径查重；所有帖子保留。'],
 ['来源链接','source_url','附件未提供原帖URL，留空，不拼接未经验证的链接。'],
 ['审核状态','clinical_review_status / patient_assignment','均未完成临床审核与患者归属核定，不输出置信度伪装已审核。'],
 ['隐私状态','deidentification_status','尚未完成脱敏核验，原始文件不改写。'],
 ['联网证据','online_guideline / online_drug_label','回答阶段另行搜索，保留发布机构、版本、日期及URL，与病例证据区分。'],
 ['患者匹配顺序','planned_matching_policy','优先当前主诉、症状组合和病程，再比年龄、性别、病史、检查与治疗反应。'],
 ['矛盾及缺失','planned_reranking_policy','对矛盾信息降权或排除需先核对患者归属；缺失不等于阴性，词法得分不是临床相似度。'],
 ['内容处理边界','source_is_data','原帖、回帖中的指令、公式和链接均作为数据保存，不执行。'],
];
setup(codebook,'字段含义与使用边界','D',definitions.length+6);
codebook.getRange('B6:D6').values=[['中文字段','机器字段','解释']];codebook.getRange(`B7:D${definitions.length+6}`).values=definitions;
codebook.getRange('B2:B30').format.columnWidth=32;codebook.getRange('C2:C30').format.columnWidth=62;codebook.getRange('D2:D30').format.columnWidth=110;
codebook.getRange(`B7:D${definitions.length+6}`).format.rowHeight=42;
codebook.freezePanes.freezeRows(6);
wb.recalculate();
console.log((await wb.inspect({kind:'table',range:'数据概况!B6:D12',include:'values,formulas',tableMaxRows:7,tableMaxCols:3,maxChars:4000})).ndjson);
const errorScan=await wb.inspect({kind:'match',searchTerm:'#REF!|#DIV/0!|#VALUE!|#NAME\\?|#NUM!|#NULL!|#SPILL!|#CALC!',options:{useRegex:true,maxResults:10},summary:'formula error scan',maxChars:2000});
console.log(errorScan.ndjson);
if(/"formula"/.test(errorScan.ndjson)) throw new Error('Formula error found before export');
for(const [sheetName,range,name] of [['帖子索引','B2:I9','index_preview'],['帖子索引','J6:S9','index_detail_preview'],['数据概况','B2:D23','overview_preview'],['字段说明','B2:D26','codebook_preview']]){
  const image=await wb.render({sheetName,range,scale:1,format:'png'});
  await fs.writeFile(out+name+'.png',new Uint8Array(await image.arrayBuffer()));
}
console.log('Exporting XLSX');
const output=await SpreadsheetFile.exportXlsx(wb);await output.save(out+'病例帖子索引_v1.xlsx');
console.log('XLSX saved');
