// Plaintext spellings accepted by Element Desktop 1.12.25 (Emojibase 17).
const faces = new Map();
for (const [emoji, spellings] of [
  ["😄", ":-D :D =-D =D"],
  ["😆", "X-D XD x-D xD"],
  ["🤣", ":'-D :'D ='-D ='D"],
  ["😂", ":') :'-) :'-] :'-} :'] :'} =') ='-) ='-] ='-} ='] ='}"],
  ["🙂", ":) :-) :-] :-} :] :} =) =-) =-] =-} =] =}"],
  ["😉", ";) ;-) ;-] ;-} ;] ;}"],
  ["😊", ":-> :> =-> =>"],
  ["😇", "O:) O:-) O:-] O:-} O:] O:} O=) O=-) O=-] O=-} O=] O=} o:) o:-) o:-] o:-} o:] o:} o=) o=-) o=-] o=-} o=] o=}"],
  ["😘", ":-X :-x :X :x =-X =-x =X =x"],
  ["😚", ":* :-* =* =-*"],
  ["😛", ":-P :-p :P :p =-P =-p =P =p"],
  ["😜", ";-P ;-p ;P ;p"],
  ["😝", "X-P XP x-P x-p xP xp"],
  ["🤔", ":-L :-l :L :l =-L =-l =L =l"],
  ["🤐", ":-Z :-z :Z :z =-Z =-z =Z =z"],
  ["😐️", ":-| :| =-| =|"],
  ["😶", ":# :-# =# =-#"],
  ["😏", ":-J :-j :J :j =-J =-j =J =j"],
  ["😒", ":-? :? =-? =?"],
  ["😬", "8-D 8D"],
  ["🤢", "%( %-( %-[ %-{ %[ %{"],
  ["🥴", ":& :-& =& =-&"],
  ["😵", "X-O XO x-o xo"],
  ["😎", "8) 8-) 8-] 8-} 8] 8}"],
  ["🤓", ":-B :B =-B =B"],
  ["😕", ":-/ :-\\ :/ :\\ =-/ =-\\ =/ =\\"],
  ["☹️", ":( :-( :-[ :-{ :[ :{ =( =-( =-[ =-{ =[ ={"],
  ["😲", ":-O :-o :O :o =-O =-o =O =o"],
  ["😳", ":$ :-$ =$ =-$"],
  ["😧", ":-S :-s :S :s =-S =-s =S =s"],
  ["😢", ":'( :'-( :'-[ :'-{ :'[ :'{ ='( ='-( ='-[ ='-{ ='[ ='{"],
  ["😭", ":'-O :'-o :'O :'o ='-O ='-o ='O ='o"],
  ["😱", "D-X D-x DX Dx"],
  ["😖", "X( X-( X-[ X-{ X[ X{ x( x-( x-[ x-{ x[ x{"],
  ["😓", ":-< :< =-< =<"],
  ["😩", "D-: D-= D: D="],
  ["😫", ":-C :-c :C :c =-C =-c =C =c"],
  ["😡", ">:-/ >:-\\ >:/ >:\\ >=-/ >=-\\ >=/ >=\\"],
  ["🤬", ":-@ :@ =-@ =@"],
  ["😈", ">:) >:-) >:-] >:-} >:] >:} >=) >=-) >=-] >=-} >=] >=}"],
  ["👿", ">:( >:-( >:-[ >:-{ >:[ >:{ >=( >=-( >=-[ >=-{ >=[ >={"],
  ["👹", ">0) >0-) >0-] >0-} >0] >0}"],
  ["😽", ":-3 :3 =-3 =3"],
  ["💔", "</3"],
  ["❤️", "<3"],
  ["🤘", "\\M/ \\m/"],
  ["🧙‍♂️", ":{> ={>"],
  ["🧛", ":-E :E =-E =E"],
  ["🧟", "8# 8-#"],
]) {
  for (const spelling of spellings.split(" ")) faces.set(spelling, emoji);
}

export function emojiForEmoticon(text) { return faces.get(text); }

// Only replace the word just completed. A URL, a mention token and the
// remaining text after the caret must survive the edit.
export function replaceEmoticon(input, sending) {
  const text = input.value(), selection = input.selected_range();
  if (!sending && selection.start !== selection.end) return;
  const end = sending ? text.length : selection.end;
  const tail = text.slice(Math.max(0, end - 6), end);
  const match = (sending ? /(?:^|\s)(\S{1,4})$/ : /(?:^|\s)(\S{1,4})(\s)$/).exec(tail);
  const emoji = match && faces.get(match[1]);
  if (!emoji) return;
  const space = match[2] || "";
  const start = end - match[1].length - space.length;
  if (start && !/\s/.test(text[start - 1])) return;
  if (input.tokens().some(t => t.range.end > start && t.range.start < end)) return;
  input.set_selected_range({start, end});
  input.replace(emoji + space);
  return true;
}
