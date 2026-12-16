// 파일 주고받기 모의 폼(5차 G19): 표준 열기·저장 대화상자를 띄우는 시험 대상. 모든 데이터는 가상이다.
//   EwwMockFileForm.exe <상태.json> [old]
// "내보내기"는 표준 저장 대화상자를 띄우고, 고른 경로에 CSV(머리 줄 + 3줄)를 쓴다(덮어쓰기 물음 켬, 확장자 csv 자동).
// "가져오기"는 표준 열기 대화상자를 띄우고, 고른 파일의 줄 수를 상태에 적는다.
// "스크립트 내보내기"는 배치 파일 형식(확장자 bat 자동)으로 저장하는 저장 대화상자다(프로그램이 막는 종류의 확장자를 붙이는 경우, G19 검토 4).
// "경고 후 내보내기"는 저장 대화상자를 띄우고 1.5초 뒤에 주인 창 쪽에 가상의 경고 창(모드 없음)을 하나 띄운다(뜻밖의 창, G19 검토 6).
// old를 주면 옛 방식 대화상자(AutoUpgradeEnabled=false), 아니면 새 방식(Windows Vista 이후의 공용 대화상자)을 쓴다.
// 상태(내보낸 경로, 가져온 경로·줄 수, 대화상자 결과)는 바뀔 때마다 JSON 파일에 쓴다(시험 판정용).
using System;
using System.Drawing;
using System.IO;
using System.Text;
using System.Windows.Forms;

public class FileForm : Form
{
    string statePath;
    bool upgrade;
    string exported = "", imported = "", lastResult = "";
    int lines = -1, exports = 0, imports = 0;
    string last = "";
    Timer writer = new Timer();

    public FileForm(string path, bool newStyle)
    {
        statePath = path; upgrade = newStyle;
        Text = "파일 주고받기 - 모의 폼";
        ClientSize = new Size(360, 120);
        StartPosition = FormStartPosition.Manual;
        Location = new Point(120, 80);
        Font = new Font("맑은 고딕", 9f);
        Button ex = new Button(); ex.Text = "내보내기"; ex.Location = new Point(20, 20); ex.Size = new Size(100, 30);
        ex.Click += delegate { Export(); };
        Button im = new Button(); im.Text = "가져오기"; im.Location = new Point(140, 20); im.Size = new Size(100, 30);
        im.Click += delegate { Import(); };
        Button sc = new Button(); sc.Text = "스크립트 내보내기"; sc.Location = new Point(20, 64); sc.Size = new Size(140, 30);
        sc.Click += delegate { ExportScript(); };
        Button wx = new Button(); wx.Text = "경고 후 내보내기"; wx.Location = new Point(180, 64); wx.Size = new Size(140, 30);
        wx.Click += delegate { WarnThenExport(); };
        Controls.Add(ex); Controls.Add(im); Controls.Add(sc); Controls.Add(wx);
        writer.Interval = 200;
        writer.Tick += delegate { WriteState(); };
        writer.Start();
        Shown += delegate { WriteState(); };
    }

    void Export()
    {
        using (SaveFileDialog d = new SaveFileDialog())
        {
            d.Title = "내보내기";
            d.Filter = "CSV 파일 (*.csv)|*.csv|모든 파일 (*.*)|*.*";
            d.DefaultExt = "csv"; d.AddExtension = true; d.OverwritePrompt = true;
            d.AutoUpgradeEnabled = upgrade;
            DialogResult r = d.ShowDialog(this);
            lastResult = "save:" + r.ToString();
            if (r != DialogResult.OK) return;
            File.WriteAllText(d.FileName, "품명,수량\r\n원단A,12\r\n원단B,40\r\n단추,7\r\n", new UTF8Encoding(false));
            exported = d.FileName; exports++;
        }
    }

    void ExportScript()
    {
        using (SaveFileDialog d = new SaveFileDialog())
        {
            d.Title = "스크립트 내보내기";
            d.Filter = "배치 파일 (*.bat)|*.bat";
            d.DefaultExt = "bat"; d.AddExtension = true; d.OverwritePrompt = true;
            d.AutoUpgradeEnabled = upgrade;
            DialogResult r = d.ShowDialog(this);
            lastResult = "script:" + r.ToString();
            if (r != DialogResult.OK) return;
            File.WriteAllText(d.FileName, "rem 가상 내보내기(실행하지 않음)\r\n", new UTF8Encoding(false));
            exported = d.FileName; exports++;
        }
    }

    void WarnThenExport()
    {
        Timer t = new Timer();
        t.Interval = 1500;
        t.Tick += delegate
        {
            t.Stop();
            Form f = new Form();
            f.Text = "세션 경고 - 모의";
            f.ClientSize = new Size(260, 70);
            f.StartPosition = FormStartPosition.Manual;
            f.Location = new Point(520, 80);
            f.FormBorderStyle = FormBorderStyle.FixedDialog;
            Label l = new Label(); l.Text = "세션이 곧 끝납니다(가상 경고)."; l.AutoSize = true; l.Location = new Point(12, 20);
            f.Controls.Add(l);
            f.Owner = this;
            f.Show();
        };
        t.Start();
        Export();
    }

    void Import()
    {
        using (OpenFileDialog d = new OpenFileDialog())
        {
            d.Title = "가져오기";
            d.Filter = "모든 파일 (*.*)|*.*";
            d.AutoUpgradeEnabled = upgrade;
            DialogResult r = d.ShowDialog(this);
            lastResult = "open:" + r.ToString();
            if (r != DialogResult.OK) return;
            imported = d.FileName; imports++;
            lines = File.ReadAllLines(d.FileName).Length;
        }
    }

    static string Q(string s)
    {
        StringBuilder b = new StringBuilder("\"");
        foreach (char c in s ?? "")
        {
            if (c == '"' || c == '\\') b.Append('\\').Append(c);
            else if (c < 32) b.Append(' ');
            else b.Append(c);
        }
        return b.Append('"').ToString();
    }

    void WriteState()
    {
        string s = "{" + Q("exported") + ":" + Q(exported) + "," + Q("exports") + ":" + exports + "," + Q("imported") + ":" + Q(imported) + ","
            + Q("imports") + ":" + imports + "," + Q("lines") + ":" + lines + "," + Q("result") + ":" + Q(lastResult) + "}";
        if (s == last) return;
        try { File.WriteAllText(statePath + ".tmp", s, new UTF8Encoding(false)); File.Copy(statePath + ".tmp", statePath, true); last = s; }
        catch (IOException) { }
    }

    [STAThread]
    public static void Main(string[] args)
    {
        Application.EnableVisualStyles();
        Application.Run(new FileForm(args.Length > 0 ? args[0] : "file_form_state.json", !(args.Length > 1 && args[1] == "old")));
    }
}
