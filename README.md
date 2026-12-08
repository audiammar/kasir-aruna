# Kasir Aruna

Aplikasi kasir multi-menu untuk Windows. Server memakai Python 3 dan SQLite bawaan Python; tidak perlu memasang paket Python atau Node tambahan.

## Pratinjau UI di Vercel

Vercel menampilkan produk contoh dan mendukung simulasi pesanan di browser. Stok demo dapat berubah selama halaman terbuka, tetapi pesanan dan perubahan stok tidak dikirim ke server dan akan direset saat halaman dimuat ulang. Pengelolaan produk dinonaktifkan. Deployment statis ini tidak menjalankan server Python atau database SQLite aplikasi. Untuk transaksi sungguhan, jalankan server lokal sesuai petunjuk di bawah; penggunaan cloud memerlukan backend dan database yang di-host terpisah.

## Menjalankan server dan web di komputer kasir utama

Server menyimpan database dan melayani web. Jalankan server pada komputer yang akan menjadi komputer kasir utama:

1. Pastikan Python 3 tersedia. Tidak perlu memasang paket Python tambahan.
2. Buka folder aplikasi di File Explorer.
3. Klik dua kali `Jalankan-Kasir-Aruna.bat`. Jendela terminal akan menampilkan status server, lokasi database, dan alamat jaringan. Script juga mencoba membuka web kasir pada browser komputer tersebut.
4. Jika browser tidak terbuka otomatis, buka browser pada komputer server dan kunjungi **http://127.0.0.1:8765**.
5. Jika Windows Firewall bertanya, izinkan akses hanya pada jaringan **Private** milik toko.
6. Jangan tutup jendela server saat aplikasi sedang digunakan.

### Menjalankan server lewat terminal

Jika ingin menjalankannya manual:

1. Buka PowerShell pada folder aplikasi.
2. Jalankan:

   ```powershell
   py -3 server.py --open-browser
   ```

3. Jika perintah `py` tidak tersedia tetapi `python` tersedia, gunakan:

   ```powershell
   python server.py --open-browser
   ```

## Membuka web di komputer kasir lain

1. Pastikan server di komputer kasir utama sudah berjalan dan jendela server tetap terbuka.
2. Sambungkan perangkat kasir lain ke Wi-Fi/LAN toko yang sama.
3. Di jendela server, cari baris **“Di perangkat lain pada Wi-Fi/LAN toko”**. Buka salah satu alamat yang sesuai di browser perangkat lain, contohnya **http://192.168.1.20:8765**.
4. Jangan gunakan `127.0.0.1` pada perangkat lain: alamat itu menunjuk ke perangkat itu sendiri, bukan komputer server.

Jika web tidak dapat dibuka, pastikan perangkat berada pada jaringan yang sama, server masih berjalan, dan Windows Firewall mengizinkan Python pada jaringan **Private**. Gunakan alamat LAN terbaru yang dicetak server jika alamat komputer berubah. Server harus tetap menyala agar perangkat lain dapat mengakses data.

## Menghentikan server

- Pada komputer kasir utama, fokuskan jendela terminal server lalu tekan **Ctrl+C**.
- Menutup browser tidak menghentikan server. Sebaliknya, menghentikan server memutus akses web dari semua perangkat hingga server dijalankan kembali.

## Data dan pencadangan

- Database `aruna.db` dibuat otomatis di folder aplikasi. Produk contoh `BRG-01` dengan stok awal 5 unit hanya dibuat saat database pertama kali dibuat.
- Semua perangkat memakai database yang sama. Reservasi mengurangi stok dalam transaksi database, sehingga permintaan bersamaan tidak dapat mengurangi stok di bawah nol.
- Klik **Tambah ke pesanan** pada menu, masukkan jumlah yang ingin ditambahkan, lalu buka keranjang. Angka pada tombol keranjang menunjukkan jumlah jenis menu, bukan total porsi; di dalam keranjang nama dan jumlah tiap menu ditampilkan dan jumlahnya bisa diedit. Jika tombol menu diklik lagi, jumlah baru ditambahkan ke jumlah menu tersebut di keranjang. Sebelum pesanan dikonfirmasi, kasir memeriksa stok terbaru. Jika satu menu saja stoknya kurang atau tidak tersedia, konfirmasi diblokir dan pesanan tidak dibuat; kasir dapat mengubah jumlah atau menghapus menu tersebut. Server memeriksa kembali stok saat konfirmasi, dan jika stok berubah, seluruh pesanan tetap dibatalkan tanpa mengurangi stok menu lain.
- Produk dapat ditambah, diedit, stoknya diperbarui, atau dinonaktifkan dari menu **Kelola produk**. Reservasi lama tetap ada di riwayat.
- Untuk mencadangkan data, hentikan server dengan `Ctrl+C`, lalu salin `aruna.db` ke lokasi aman.
- Jangan menghapus `aruna.db` untuk menghentikan aplikasi: file itu berisi produk, stok, dan riwayat.

## Catatan pemakaian

Aplikasi ini ditujukan untuk jaringan lokal toko yang dipercaya. Batasi akses server ke jaringan **Private** toko; jangan teruskan port 8765 ke internet atau router publik. Alur ini mencatat pesanan/reservasi barang, bukan pembayaran, pengiriman, atau laporan keuangan.
