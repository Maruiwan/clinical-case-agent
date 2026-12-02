"""Text-only recall utilities. These terms are retrieval cues, not clinical findings."""
import re

SYMPTOMS = '月经稀发 月经量少 月经不调 闭经 痛经 发热 发烧 低热 高热 咳嗽 咳痰 咯血 胸痛 胸闷 气促 气短 呼吸困难 呼吸衰竭 腹痛 腹胀 腹泻 便秘 便血 黑便 呕血 恶心 呕吐 反酸 黄疸 头痛 头晕 眩晕 晕厥 昏迷 意识障碍 意识不清 抽搐 惊厥 麻木 无力 乏力 口渴 多饮 多尿 少尿 无尿 血尿 蛋白尿 尿频 尿急 尿痛 水肿 浮肿 皮疹 红斑 紫癜 瘙痒 瘀斑 出血 关节痛 腰痛 腰背痛 腰胀痛 淋巴结肿大 肿块 包块 体重下降 消瘦 盗汗 心悸 心慌 心动过速 心动过缓 低血压 高血压 休克 发绀 口苦 大便干燥 怕冷 乳胀 泡沫痰'.split()
SYMPTOMS += ['口吐白沫','大汗','出汗','心跳骤停','咽痛','关节疼痛']
SYM = re.compile('|'.join(map(re.escape,sorted(SYMPTOMS,key=len,reverse=True))))

def tokenize(text):
    terms=[]
    for m in re.finditer(r'[\u3400-\u9fff]+|[a-zA-Z]+[a-zA-Z0-9]*|\d+(?:\.\d+)?',text.lower()):
        t=m.group()
        if '\u3400'<=t[0]<='\u9fff':
            terms.extend(t[i:i+2] for i in range(len(t)-1))
            if len(t)==1:terms.append(t)
        else:terms.append(t)
    return ' '.join(terms)
