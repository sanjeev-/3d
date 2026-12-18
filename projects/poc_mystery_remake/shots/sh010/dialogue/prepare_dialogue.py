"""Prepare a casual temp track and phoneme timings using CMU pronunciations.
Phrase boundaries come from measured silences in the local synthetic take.
Within phrases, phoneme durations are artist-timed estimates, not forced alignment.
"""
import json,re,wave,subprocess,csv
from pathlib import Path
import numpy as np
D=Path(__file__).resolve().parent
text="He's all here. Every step of him. Almost every minute. Photos, some video. A complete report. So...everything as we agreed."
dictionary={}
for line in Path('/Users/sanjeev/nltk_data/corpora/cmudict/cmudict').read_text().splitlines():
 fields=line.split()
 if len(fields)>2:dictionary.setdefault(fields[0].lower(),fields[2:])
dictionary['every']=['EH1','V','R','IY0'];dictionary['of']=['AH0','V']
phrases=[("He's all here.",0,.938639,.45),('Every step of him.',1.187120,2.613424,.40),('Almost every minute.',2.866848,4.214512,.40),('Photos,',4.481814,5.284535,.22),('some video.',5.528571,6.420680,.45),('A complete report.',6.672789,7.943356,.50),('So...',8.199546,8.700590,.65),('everything as we agreed.',8.932562,10.469252,.75)]
raw=subprocess.check_output(['ffmpeg','-v','error','-i',str(D/'viktor_temp.caf'),'-f','s16le','-ac','1','-ar','22050','-'])
samples=np.frombuffer(raw,dtype='<i2');rate=22050;audio=[np.zeros(int(.5*rate),dtype='<i2')];cursor=.5;events=[];word_events=[];phrase_events=[];trans=[]
def weight(phone):
 p=re.sub('[012]','',phone)
 if p in ['AA','AE','AH','AO','AW','AY','EH','ER','EY','IH','IY','OW','OY','UH','UW']:
  return (.13 if phone.endswith('1') else .10 if phone.endswith('2') else .065)*(1.25 if p in ['AW','AY','EY','OW','OY'] else 1)
 return .055 if p in ['P','B','T','D','K','G'] else .08 if p in ['F','V','S','Z','SH','ZH','TH','DH','CH','JH'] else .065
for sentence,start,end,pause in phrases:
 words=re.findall("[A-Za-z']+",sentence);phonewords=[dictionary[w.lower()] for w in words]
 chunk=samples[round(start*rate):round(end*rate)].copy();dur=len(chunk)/rate
 # Tiny edge fades suppress splice clicks while retaining the speech envelope.
 n=min(80,len(chunk)//10);chunk[:n]=(chunk[:n]*np.linspace(0,1,n)).astype('<i2');chunk[-n:]=(chunk[-n:]*np.linspace(1,0,n)).astype('<i2')
 audio.extend([chunk,np.zeros(round(pause*rate),dtype='<i2')])
 total=sum(weight(p) for ps in phonewords for p in ps)+.018*(len(words)-1)
 scale=dur/total;t=cursor
 for wi,(word,phones) in enumerate(zip(words,phonewords)):
  ws=t
  for p in phones:
   d=weight(p)*scale;events.append({'word':word,'phoneme':re.sub('[012]','',p),'stressed_phoneme':p,'start':round(t,5),'end':round(t+d,5)});t+=d
  word_events.append({'word':word,'start':round(ws,5),'end':round(t,5)})
  if wi<len(words)-1:t+=.018*scale
 phrase_events.append({'text':sentence,'start':cursor,'end':cursor+dur,'pause_after':pause})
 trans.append((sentence,' | '.join(' '.join(ps) for ps in phonewords)))
 cursor+=(len(chunk)+round(pause*rate))/rate
joined=np.concatenate(audio)
with wave.open(str(D/'viktor_dialogue.wav'),'wb') as out:
 out.setnchannels(1);out.setsampwidth(2);out.setframerate(rate);out.writeframes(joined.tobytes())
result={'text':text,'voice':'Temporary synthetic Daniel (macOS), pitch 0.9, rate 0.43','fps':24,'duration':len(joined)/rate,'timing_method':'Measured phrase boundaries; duration-weighted phoneme timing inside each phrase; hand-set casual pauses. Not forced alignment.','phrases':phrase_events,'words':word_events,'phonemes':events}
(D/'dialogue_timing.json').write_text(json.dumps(result,indent=2))
with (D/'phonemes.csv').open('w') as out:
 w=csv.writer(out);w.writerow(['word','phoneme','start_seconds','end_seconds','start_frame','end_frame'])
 for e in events:w.writerow([e['word'],e['stressed_phoneme'],e['start'],e['end'],1+round(e['start']*24),1+round(e['end']*24)])
(D/'phoneme_transcription.md').write_text('# SH010 — Viktor dialogue\n\n'+text+'\n\nARPAbet; 1 = primary stress, 2 = secondary stress, 0 = unstressed. Bars separate words. Casual English pronunciation.\n\n'+'\n\n'.join(s+'\n\n`'+p+'`' for s,p in trans)+f'\n\nDuration: {len(joined)/rate:.2f}s including lead-in and tail. Phonemes: {len(events)}.\n\n'+result['timing_method']+'\n')
print('PREPARED',len(events),'phonemes',len(joined)/rate,'seconds')
