# iyi-anything 0.1

Komut satırı programını iyi'ye taşırken "eskisi gibi mi davranıyor?" sorusunu cevaplar.
iyi 0.22.0 ile yazıldı. Planın tamamı: [ROADMAP.md](ROADMAP.md). Testleri Linux ve Windows'ta geçti.

## İndir

    git clone https://github.com/Raldexx/iyi-anything
    cd iyi-anything

## Derle ve test et

    iyi build iyi-anything.iyi -o iyi-anything
    iyi test

Testler `python3` ister. Windows'ta genellikle adı `python`'dır:

    set PYTHON=python          (CMD)
    $env:PYTHON="python"       (PowerShell)
    iyi test

## Dene (examples klasöründe)

    cd examples
    iyi build upper.iyi -o upper_iyi
    ../iyi-anything record cases.jsonl -- python3 upper.py
    ../iyi-anything replay -- ./upper_iyi

Beklenen: `2/3 geçti`. Türkçe harfli örnek kalır, çünkü iyi 0.22.0'ın
`upcase`'i yalnızca ASCII harfleri çeviriyor.

## Örnek biçimi (cases.jsonl, her satır bir örnek)

    {"name":"ad","args":["a"],"stdin":"metin","env":{"X":"1"}}

Yalnız `name` zorunlu. Kayıt `.iyi-anything/recorded.jsonl` dosyasına yazılır;
ortam değişkenleri ve çıktılar açık metindir, gizli bilgi koyma.

## Çıkış kodları

0 hepsi geçti, 1 fark var veya kararsız örnek var, 2 araç hatası.

## Sınırlar

- Yalnız stdout, stderr ve çıkış kodu karşılaştırılır; yazılan dosyalar değil.
- Her örnek boş bir klasörde çalışır. Komutta adı geçen dosyalar tam yola çevrilir.
- Çıktı UTF-8 olmalı.
- Windows'ta `\r\n` ile `\n` aynı sayılır.
- `record`, hiçbir örnek 0 çıkış koduyla bitmiyorsa durur; en az bir başarılı örnek ekle.
- Sandbox yok: eski program gerçekten çalışır.
