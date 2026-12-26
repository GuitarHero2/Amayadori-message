import { UILang } from "./i18n";

export type DayPeriod =
  | "early_morning"
  | "morning"
  | "noon"
  | "afternoon"
  | "evening"
  | "night"
  | "late_night";

export function getDayPeriod(date = new Date()): DayPeriod {
  const h = date.getHours();
  if (h >= 5 && h < 7) return "early_morning";
  if (h >= 7 && h < 11) return "morning";
  if (h >= 11 && h < 13) return "noon";
  if (h >= 13 && h < 17) return "afternoon";
  if (h >= 17 && h < 20) return "evening";
  if (h >= 20 && h < 23) return "night";
  return "late_night";
}

type GreetingFn = (name: string) => string;

const EN_GREETINGS: Record<DayPeriod, GreetingFn[]> = {
  early_morning: [
    (n) => `Quiet dawn, ${n}`,
    (n) => `Up before the rain clears, ${n}?`,
    (n) => `Early light over the eaves, ${n}`,
    (n) => `A gentle start, ${n}`
  ],
  morning: [
    (n) => `Good morning, ${n}`,
    (n) => `Morning rain & fresh mail, ${n}`,
    (n) => `Your archive awaits, ${n}`,
    (n) => `Coffee and catch-up, ${n}?`,
    (n) => `Ready for the morning, ${n}`
  ],
  noon: [
    (n) => `Midday shelter, ${n}`,
    (n) => `A quiet noon break, ${n}`,
    (n) => `Checking in at noon, ${n}?`,
    (n) => `Halfway through the day, ${n}`
  ],
  afternoon: [
    (n) => `Good afternoon, ${n}`,
    (n) => `Calm afternoon in the rain, ${n}`,
    (n) => `Your afternoon archive, ${n}`,
    (n) => `Slow down for a moment, ${n}`,
    (n) => `Everything saved dry, ${n}`
  ],
  evening: [
    (n) => `Good evening, ${n}`,
    (n) => `Dusk settles in, ${n}`,
    (n) => `Warm lights, quiet inbox, ${n}`,
    (n) => `Winding down under the eaves, ${n}`,
    (n) => `Evening check-in, ${n}`
  ],
  night: [
    (n) => `Cozy night, ${n}`,
    (n) => `Rain taps on the glass, ${n}`,
    (n) => `Nighttime shelter, ${n}`,
    (n) => `All quiet tonight, ${n}`,
    (n) => `Your archive, ${n}`
  ],
  late_night: [
    (n) => `Still awake, ${n}?`,
    (n) => `Late-night quiet, ${n}`,
    (n) => `Midnight rain keeps watch, ${n}`,
    (n) => `Only soft rain out there, ${n}`,
    (n) => `Burning the midnight oil, ${n}?`
  ]
};

const ES_GREETINGS: Record<DayPeriod, GreetingFn[]> = {
  early_morning: [
    (n) => `Madrugada tranquila, ${n}`,
    (n) => `¡Qué pronto, ${n}!`,
    (n) => `Primera luz bajo la lluvia, ${n}`,
    (n) => `Empezando suave el día, ${n}`
  ],
  morning: [
    (n) => `Buenos días, ${n}`,
    (n) => `Tu archivo de esta mañana, ${n}`,
    (n) => `Café y correos al día, ${n}`,
    (n) => `Mañana serena bajo techo, ${n}`
  ],
  noon: [
    (n) => `Buen mediodía, ${n}`,
    (n) => `Un respiro a mediodía, ${n}`,
    (n) => `Todo seco y guardado, ${n}`,
    (n) => `A mitad del día, ${n}`
  ],
  afternoon: [
    (n) => `Buenas tardes, ${n}`,
    (n) => `Tarde tranquila de lluvia, ${n}`,
    (n) => `Tu archivo de la tarde, ${n}`,
    (n) => `Un momento de calma, ${n}`
  ],
  evening: [
    (n) => `Buenas tardes-noches, ${n}`,
    (n) => `Cae el anochecer, ${n}`,
    (n) => `Luces cálidas y buzón en orden, ${n}`,
    (n) => `Cerrando el día, ${n}`
  ],
  night: [
    (n) => `Buenas noches, ${n}`,
    (n) => `Lluvia suave en la ventana, ${n}`,
    (n) => `Refugio nocturno, ${n}`,
    (n) => `Todo tranquilo esta noche, ${n}`
  ],
  late_night: [
    (n) => `¿Sigues despierto, ${n}?`,
    (n) => `Silencio de madrugada, ${n}`,
    (n) => `Medianoche bajo la lluvia, ${n}`,
    (n) => `Solo se oye la lluvia, ${n}`
  ]
};

const SV_GREETINGS: Record<DayPeriod, GreetingFn[]> = {
  early_morning: [
    (n) => `Tidig morgon, ${n}`,
    (n) => `Uppe före gryningen, ${n}?`,
    (n) => `Lugn start i regnet, ${n}`,
    (n) => `Första ljuset över takfoten, ${n}`
  ],
  morning: [
    (n) => `God morgon, ${n}`,
    (n) => `Kaffe och morgonpost, ${n}`,
    (n) => `Ditt arkiv väntar, ${n}`,
    (n) => `Torrt och tryggt i regnet, ${n}`
  ],
  noon: [
    (n) => `Mitt på dagen, ${n}`,
    (n) => `En lugn lunchpaus, ${n}`,
    (n) => `Halvvägs genom dagen, ${n}`,
    (n) => `Allt sparat och klart, ${n}`
  ],
  afternoon: [
    (n) => `God eftermiddag, ${n}`,
    (n) => `Lugn eftermiddag, ${n}`,
    (n) => `Ditt arkiv i eftermiddagsregnet, ${n}`,
    (n) => `En stilla stund, ${n}`
  ],
  evening: [
    (n) => `God kväll, ${n}`,
    (n) => `Skymningen lägger sig, ${n}`,
    (n) => `Varmt sken och lugn inkorg, ${n}`,
    (n) => `Skön kväll under takfoten, ${n}`
  ],
  night: [
    (n) => `Mysig kväll, ${n}`,
    (n) => `Regnet smattrar mot rutan, ${n}`,
    (n) => `Nattligt skydd, ${n}`,
    (n) => `Allt lugnt i natt, ${n}`
  ],
  late_night: [
    (n) => `Fortfarande vaken, ${n}?`,
    (n) => `Sen natt i regnet, ${n}`,
    (n) => `Stilla midnatt, ${n}`,
    (n) => `Bara regnet hörs ute, ${n}`
  ]
};

const JA_GREETINGS: Record<DayPeriod, GreetingFn[]> = {
  early_morning: [
    (n) => `静かな夜明けですね、${n}`,
    (n) => `早起きですね、${n}`,
    (n) => `雨上がりの朝焼け前、${n}`,
    (n) => `穏やかな一日の始まり、${n}`
  ],
  morning: [
    (n) => `おはようございます、${n}`,
    (n) => `朝雨と新しいお便り、${n}`,
    (n) => `コーヒーと一緒に確認しましょう、${n}`,
    (n) => `今朝のアーカイブです、${n}`
  ],
  noon: [
    (n) => `お昼の雨宿り、${n}`,
    (n) => `ほっと一息つきましょう、${n}`,
    (n) => `正午のアーカイブ、${n}`,
    (n) => `今日も折り返しですね、${n}`
  ],
  afternoon: [
    (n) => `こんにちは、${n}`,
    (n) => `静かな午後の雨ですね、${n}`,
    (n) => `大切なメールも濡れずに保存中、${n}`,
    (n) => `少しだけ休憩しませんか、${n}`
  ],
  evening: [
    (n) => `こんばんは、${n}`,
    (n) => `夕暮れの軒先へようこそ、${n}`,
    (n) => `灯りと静かな受信箱、${n}`,
    (n) => `今日もお疲れさまでした、${n}`
  ],
  night: [
    (n) => `静かな夜ですね、${n}`,
    (n) => `窓を叩く雨音、${n}`,
    (n) => `夜の雨宿り、${n}`,
    (n) => `今夜も穏やかです、${n}`
  ],
  late_night: [
    (n) => `まだ起きていますか、${n}？`,
    (n) => `深夜の静けさ、${n}`,
    (n) => `雨音だけが聞こえる時間、${n}`,
    (n) => `無理せずおやすみくださいね、${n}`
  ]
};

const FR_GREETINGS: Record<DayPeriod, GreetingFn[]> = {
  early_morning: [
    (n) => `Douce aube, ${n}`,
    (n) => `Déjà debout, ${n} ?`,
    (n) => `Première lueur sous la pluie, ${n}`,
    (n) => `Un réveil tout en douceur, ${n}`
  ],
  morning: [
    (n) => `Bonjour, ${n}`,
    (n) => `Pluie du matin et courrier frais, ${n}`,
    (n) => `Café et lecture tranquille, ${n} ?`,
    (n) => `Votre archive est prête, ${n}`
  ],
  noon: [
    (n) => `Bon midi, ${n}`,
    (n) => `Une pause à l'abri, ${n}`,
    (n) => `Déjà la moitié de la journée, ${n}`,
    (n) => `Tout est bien au sec, ${n}`
  ],
  afternoon: [
    (n) => `Bon après-midi, ${n}`,
    (n) => `Après-midi paisible sous la pluie, ${n}`,
    (n) => `Votre archive de l'après-midi, ${n}`,
    (n) => `Prenez un moment au calme, ${n}`
  ],
  evening: [
    (n) => `Bonsoir, ${n}`,
    (n) => `Le crépuscule s'installe, ${n}`,
    (n) => `Lumières chaudes et courrier rangé, ${n}`,
    (n) => `Douce fin de journée, ${n}`
  ],
  night: [
    (n) => `Bonne nuit, ${n}`,
    (n) => `La pluie effleure la vitre, ${n}`,
    (n) => `Refuge nocturne, ${n}`,
    (n) => `Tout est calme ce soir, ${n}`
  ],
  late_night: [
    (n) => `Encore éveillé, ${n} ?`,
    (n) => `Silence de minuit, ${n}`,
    (n) => `La pluie veille cette nuit, ${n}`,
    (n) => `Seule la pluie résonne dehors, ${n}`
  ]
};

const DE_GREETINGS: Record<DayPeriod, GreetingFn[]> = {
  early_morning: [
    (n) => `Stille Morgendämmerung, ${n}`,
    (n) => `Schon wach, ${n}?`,
    (n) => `Erstes Licht im Regen, ${n}`,
    (n) => `Ein ruhiger Start in den Tag, ${n}`
  ],
  morning: [
    (n) => `Guten Morgen, ${n}`,
    (n) => `Morgenregen & frische Post, ${n}`,
    (n) => `Kaffee und ein kurzer Blick, ${n}?`,
    (n) => `Dein Archiv wartet, ${n}`
  ],
  noon: [
    (n) => `Guten Mittag, ${n}`,
    (n) => `Eine ruhige Mittagspause, ${n}`,
    (n) => `Schon die Hälfte geschafft, ${n}`,
    (n) => `Alles trocken gesichert, ${n}`
  ],
  afternoon: [
    (n) => `Guten Nachmittag, ${n}`,
    (n) => `Ruhiger Nachmittag im Regen, ${n}`,
    (n) => `Dein Nachmittagsarchiv, ${n}`,
    (n) => `Einen Moment durchatmen, ${n}`
  ],
  evening: [
    (n) => `Guten Abend, ${n}`,
    (n) => `Die Dämmerung kehrt ein, ${n}`,
    (n) => `Warmes Licht, ruhiges Postfach, ${n}`,
    (n) => `Schönen Feierabend, ${n}`
  ],
  night: [
    (n) => `Gute Nacht, ${n}`,
    (n) => `Regen klopft ans Fenster, ${n}`,
    (n) => `Nächtlicher Schutzraum, ${n}`,
    (n) => `Heute Nacht ist alles ruhig, ${n}`
  ],
  late_night: [
    (n) => `Noch wach, ${n}?`,
    (n) => `Stille um Mitternacht, ${n}`,
    (n) => `Nur leiser Regen da draußen, ${n}`,
    (n) => `Späte Schicht im Regen, ${n}?`
  ]
};

const IT_GREETINGS: Record<DayPeriod, GreetingFn[]> = {
  early_morning: [
    (n) => `Alba silenziosa, ${n}`,
    (n) => `Già sveglio, ${n}?`,
    (n) => `Prima luce sotto la pioggia, ${n}`,
    (n) => `Un inizio leggero, ${n}`
  ],
  morning: [
    (n) => `Buongiorno, ${n}`,
    (n) => `Pioggia del mattino e posta nuova, ${n}`,
    (n) => `Caffè e posta al volo, ${n}?`,
    (n) => `Il tuo archivio ti aspetta, ${n}`
  ],
  noon: [
    (n) => `Buon mezzogiorno, ${n}`,
    (n) => `Una pausa al riparo, ${n}`,
    (n) => `A metà della giornata, ${n}`,
    (n) => `Tutto al sicuro e all'asciutto, ${n}`
  ],
  afternoon: [
    (n) => `Buon pomeriggio, ${n}`,
    (n) => `Pomeriggio calmo di pioggia, ${n}`,
    (n) => `Il tuo archivio del pomeriggio, ${n}`,
    (n) => `Un attimo di quiete, ${n}`
  ],
  evening: [
    (n) => `Buonasera, ${n}`,
    (n) => `Scende il crepuscolo, ${n}`,
    (n) => `Luci calde e posta in ordine, ${n}`,
    (n) => `Si chiude la giornata, ${n}`
  ],
  night: [
    (n) => `Buonanotte, ${n}`,
    (n) => `La pioggia batte sul vetro, ${n}`,
    (n) => `Rifugio notturno, ${n}`,
    (n) => `Tutto tranquillo stanotte, ${n}`
  ],
  late_night: [
    (n) => `Ancora sveglio, ${n}?`,
    (n) => `Silenzio di mezzanotte, ${n}`,
    (n) => `Fuori si sente solo la pioggia, ${n}`,
    (n) => `Notte fonda al riparo, ${n}`
  ]
};

const PT_GREETINGS: Record<DayPeriod, GreetingFn[]> = {
  early_morning: [
    (n) => `Madrugada tranquila, ${n}`,
    (n) => `Acordado tão cedo, ${n}?`,
    (n) => `Primeira luz sob a chuva, ${n}`,
    (n) => `Um começo leve, ${n}`
  ],
  morning: [
    (n) => `Bom dia, ${n}`,
    (n) => `Chuva da manhã e e-mails novos, ${n}`,
    (n) => `Café e leitura rápida, ${n}?`,
    (n) => `Seu arquivo está pronto, ${n}`
  ],
  noon: [
    (n) => `Bom meio-dia, ${n}`,
    (n) => `Uma pausa no abrigo, ${n}`,
    (n) => `Metade do dia concluída, ${n}`,
    (n) => `Tudo seco e salvo, ${n}`
  ],
  afternoon: [
    (n) => `Boa tarde, ${n}`,
    (n) => `Tarde calma de chuva, ${n}`,
    (n) => `Seu arquivo da tarde, ${n}`,
    (n) => `Um momento de tranquilidade, ${n}`
  ],
  evening: [
    (n) => `Boa noite, ${n}`,
    (n) => `O entardecer chegou, ${n}`,
    (n) => `Luzes quentes e caixa em ordem, ${n}`,
    (n) => `Encerrando o dia com calma, ${n}`
  ],
  night: [
    (n) => `Noite aconchegante, ${n}`,
    (n) => `A chuva toca a janela, ${n}`,
    (n) => `Abrigo noturno, ${n}`,
    (n) => `Tudo tranquilo hoje à noite, ${n}`
  ],
  late_night: [
    (n) => `Ainda acordado, ${n}?`,
    (n) => `Silêncio da madrugada, ${n}`,
    (n) => `Só se ouve a chuva lá fora, ${n}`,
    (n) => `Meia-noite sob o abrigo, ${n}`
  ]
};

const KO_GREETINGS: Record<DayPeriod, GreetingFn[]> = {
  early_morning: [
    (n) => `고요한 새벽이네요, ${n}`,
    (n) => `일찍 일어나셨네요, ${n}`,
    (n) => `빗소리 속 첫 빛, ${n}`,
    (n) => `차분한 하루의 시작, ${n}`
  ],
  morning: [
    (n) => `좋은 아침이에요, ${n}`,
    (n) => `아침 비와 새 메일, ${n}`,
    (n) => `커피 한 잔과 함께 확인해 보세요, ${n}`,
    (n) => `오늘 아침의 아카이브, ${n}`
  ],
  noon: [
    (n) => `점심 쉼터에 오신 걸 환영해요, ${n}`,
    (n) => `잠시 쉬어 가세요, ${n}`,
    (n) => `어느새 하루의 절반이네요, ${n}`,
    (n) => `모든 메일이 안전하게 보관 중이에요, ${n}`
  ],
  afternoon: [
    (n) => `좋은 오후예요, ${n}`,
    (n) => `비 오는 잔잔한 오후, ${n}`,
    (n) => `오후의 아카이브, ${n}`,
    (n) => `잠시 숨을 돌려 보세요, ${n}`
  ],
  evening: [
    (n) => `좋은 저녁이에요, ${n}`,
    (n) => `노을이 내려앉는 시간, ${n}`,
    (n) => `따뜻한 불빛과 조용한 메일함, ${n}`,
    (n) => `오늘도 수고하셨어요, ${n}`
  ],
  night: [
    (n) => `편안한 밤이에요, ${n}`,
    (n) => `창문을 두드리는 빗소리, ${n}`,
    (n) => `밤의 비 피하기, ${n}`,
    (n) => `오늘 밤도 고요하네요, ${n}`
  ],
  late_night: [
    (n) => `아직 깨어 계신가요, ${n}?`,
    (n) => `깊은 밤의 정적, ${n}`,
    (n) => `밖에는 빗소리만 들리네요, ${n}`,
    (n) => `무리하지 말고 푹 쉬세요, ${n}`
  ]
};

const ZH_GREETINGS: Record<DayPeriod, GreetingFn[]> = {
  early_morning: [
    (n) => `宁静的清晨，${n}`,
    (n) => `起得好早呀，${n}`,
    (n) => `雨中微光，${n}`,
    (n) => `轻柔开启新的一天，${n}`
  ],
  morning: [
    (n) => `早上好，${n}`,
    (n) => `晨雨与新邮件，${n}`,
    (n) => `喝杯咖啡慢慢看吧，${n}`,
    (n) => `早安，你的归档已准备好，${n}`
  ],
  noon: [
    (n) => `中午好，${n}`,
    (n) => `在屋檐下歇一会儿吧，${n}`,
    (n) => `今天已经过半啦，${n}`,
    (n) => `所有邮件都干爽安全地保存着，${n}`
  ],
  afternoon: [
    (n) => `下午好，${n}`,
    (n) => `安静的雨中午后，${n}`,
    (n) => `你的午后邮件归档，${n}`,
    (n) => `放慢节奏，休息片刻，${n}`
  ],
  evening: [
    (n) => `晚上好，${n}`,
    (n) => `暮色渐浓，${n}`,
    (n) => `温暖灯光与安静的收件箱，${n}`,
    (n) => `今天辛苦了，${n}`
  ],
  night: [
    (n) => `夜深了，${n}`,
    (n) => `雨声轻敲玻璃，${n}`,
    (n) => `夜晚的避雨屋檐，${n}`,
    (n) => `今晚一切都很平静，${n}`
  ],
  late_night: [
    (n) => `还没睡吗，${n}？`,
    (n) => `深夜的静谧，${n}`,
    (n) => `窗外只有轻柔的雨声，${n}`,
    (n) => `别太累，记得早点休息，${n}`
  ]
};

const BY_LANG: Record<UILang, Record<DayPeriod, GreetingFn[]>> = {
  en: EN_GREETINGS,
  es: ES_GREETINGS,
  sv: SV_GREETINGS,
  ja: JA_GREETINGS,
  fr: FR_GREETINGS,
  de: DE_GREETINGS,
  it: IT_GREETINGS,
  pt: PT_GREETINGS,
  ko: KO_GREETINGS,
  zh: ZH_GREETINGS
};

export function pickGreeting(lang: UILang, name: string, period: DayPeriod, seed: number): string {
  const table = BY_LANG[lang] || EN_GREETINGS;
  const list = table[period] || EN_GREETINGS[period];
  return list[Math.abs(seed) % list.length](name);
}
