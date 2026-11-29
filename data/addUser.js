// add user vào gg bằng việc dán vào console
(async () => {
    // DÁN 38 GMAIL CỦA BẠN VÀO ĐÂY
    const emails = `
cn2834960@gmail.com
ln9488967@gmail.com
nnns00736@gmail.com
anhn63548@gmail.com
kanh38893@gmail.com
hdai3055@gmail.com
daib41824@gmail.com
daib7046@gmail.com
nguyenkhanhngoc1419@gmail.com
caijnhin132@gmail.com
anhquan11157@gmail.com
ynhu92148@gmail.com
tkha8742@gmail.com
daibay726@gmail.com
daitam726@gmail.com
daichin726@gmail.com
xt824665@gmail.com
nga13331@gmail.com
tuduylamdong@gmail.com
danghienclub@gmail.com
lyphongcaukheanho@gmail.com
trinhhongdaklak@gmail.com
doanhuonghaiphongn@gmail.com
ngodunguongbiec@gmail.com
buihuongyenmov@gmail.com
hayencaukheanh@gmail.com
tacuonglongbienn@gmail.com
hahanhhoangmai@gmail.com
maimymedias@gmail.com
chaunamlienchieu@gmail.com
lalinhmythe@gmail.com
lehanhcool@gmail.com
dinhanhbacamv@gmail.com
buiphuongdongnaic@gmail.com
lehienbackanx@gmail.com
hualanbacgiang@gmail.com
phanhaibentres@gmail.com
vanthanhtt10102002@gmail.com
`.trim().split(/\s+/).filter(Boolean);

    const input = document.querySelector('input');

    if (!input) {
        alert('Không tìm thấy ô nhập email!');
        return;
    }

    for (const email of emails) {
        input.focus();

        const setter = Object.getOwnPropertyDescriptor(
            HTMLInputElement.prototype, 'value'
        ).set;

        setter.call(input, email);
        input.dispatchEvent(new Event('input', { bubbles: true }));

        input.dispatchEvent(new KeyboardEvent('keydown', {
            key: 'Enter',
            code: 'Enter',
            keyCode: 13,
            which: 13,
            bubbles: true
        }));

        await new Promise(resolve => setTimeout(resolve, 300));
    }

    console.log(`Đã xử lý ${emails.length} email.`);
})();
