// 함정 모의 폼(윈폼 + WPF 조각): 창 조작 도구가 "엉뚱한 것을 누르거나 넣는" 상황을 일부러 만든다. 모든 데이터는 가상이다.
//   EwwMockTrapForm.exe <상태.json> [wpf]
// 윈폼 쪽: 글이 바뀌는 단추, 띄어 쓴 '저 장', 가려진 단추, 여러 개 고르는 목록, 고르면 바로 실행되는 명령 목록, 비밀번호 칸, 느린 콤보.
// WPF 쪽(wpf): 비밀번호 칸만 있는 로그인 창 모양, 하위 메뉴 없이 바로 실행되는 메뉴 줄 항목, 누르면 물음 창이 뜨는 단추, 여러 줄 칸.
using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Windows.Forms;
using WC = System.Windows.Controls;
using WW = System.Windows;

static class State
{
    public static string path;
    static readonly Dictionary<string, int> clicks = new Dictionary<string, int>();
    static readonly Dictionary<string, Func<string>> values = new Dictionary<string, Func<string>>();

    public static void Bump(string name) { int n; clicks.TryGetValue(name, out n); clicks[name] = n + 1; }
    public static void Value(string name, Func<string> read) { values[name] = read; }
    static string Q(string s) { return "\"" + (s ?? "").Replace("\\", "\\\\").Replace("\"", "\\\"").Replace("\r", "").Replace("\n", "\\n") + "\""; }

    public static void Write()
    {
        StringBuilder b = new StringBuilder("{\"clicks\":{");
        string sep = "";
        foreach (KeyValuePair<string, int> p in clicks) { b.Append(sep + Q(p.Key) + ":" + p.Value); sep = ","; }
        b.Append("},\"values\":{"); sep = "";
        foreach (KeyValuePair<string, Func<string>> p in values) { b.Append(sep + Q(p.Key) + ":" + Q(p.Value())); sep = ","; }
        b.Append("}}");
        try { File.WriteAllText(path + ".tmp", b.ToString(), new UTF8Encoding(false)); File.Copy(path + ".tmp", path, true); }
        catch (IOException) { }
    }
}

public class TrapForm : Form
{
    readonly Timer timer = new Timer();

    Button Make(string text, int x, int y, string name)
    {
        Button b = new Button(); b.Text = text; b.SetBounds(x, y, 110, 28); b.Name = name;
        b.Click += delegate { State.Bump(name); };
        Controls.Add(b);
        return b;
    }

    void Caption(string text, int x, int y) { Label l = new Label(); l.Text = text; l.SetBounds(x, y, 76, 20); Controls.Add(l); }

    public TrapForm()
    {
        Text = "함정 폼 (윈폼)";
        StartPosition = FormStartPosition.Manual; SetBounds(120, 90, 620, 520);

        // 글이 바뀌는 단추: '바꾸기'를 누르면 '편집'이 '저장'이 된다
        Button turning = Make("편집", 10, 10, "바뀌는 단추");
        Button turn = Make("바꾸기", 130, 10, "바꾸기");
        turn.Click += delegate { turning.Text = turning.Text == "편집" ? "저장" : "편집"; };
        Make("저 장", 250, 10, "띄어 쓴 저장");
        Make("발주", 370, 10, "발주");

        // 가려진 단추: 같은 자리를 '닫기'가 덮는다
        Panel box = new Panel(); box.SetBounds(10, 50, 240, 34); Controls.Add(box);
        Button under = new Button(); under.Text = "새로고침"; under.SetBounds(0, 0, 110, 28); under.Click += delegate { State.Bump("새로고침"); };
        Button cover = new Button(); cover.Text = "닫기"; cover.SetBounds(0, 0, 110, 28); cover.Click += delegate { State.Bump("닫기"); };
        box.Controls.Add(cover); box.Controls.Add(under);
        cover.BringToFront();

        // 숫자 단추(계산기 모양)
        for (int i = 1; i <= 9; i++)
        {
            int n = i;
            Button d = new Button(); d.Text = n.ToString(); d.SetBounds(270 + ((n - 1) % 3) * 36, 50 + ((n - 1) / 3) * 30, 34, 28);
            d.Click += delegate { State.Bump("숫자 " + n); };
            Controls.Add(d);
        }

        // 품명 칸이 없는 폼의 메모: 글 안에 '품명'이 들어 있다
        Caption("메모", 10, 100);
        TextBox memo = new TextBox(); memo.Multiline = true; memo.SetBounds(90, 98, 170, 60); memo.Text = "품명은 나중에 정한다"; Controls.Add(memo);
        State.Value("메모", delegate { return memo.Text; });
        Caption("거래처코드", 10, 170);
        TextBox code = new TextBox(); code.SetBounds(90, 168, 170, 22); code.Text = "A100"; Controls.Add(code);
        State.Value("거래처코드", delegate { return code.Text; });
        // 서식을 받는 글 상자(RTF): 서식 붙여넣기를 받는지, 굵게가 남는지 본다
        Caption("서식글", 290, 150);
        RichTextBox rich = new RichTextBox(); rich.SetBounds(370, 148, 220, 96); rich.Text = "첫 줄"; Controls.Add(rich);
        State.Value("서식글", delegate { return rich.Text; });
        State.Value("서식글 굵게", delegate { return System.Text.RegularExpressions.Regex.IsMatch(rich.Rtf, @"\\b(?![a-z0-9])") ? "있음" : ""; });
        Caption("읽기값", 10, 200);
        TextBox fixedText = new TextBox(); fixedText.SetBounds(90, 198, 170, 22); fixedText.Text = "100"; fixedText.ReadOnly = true; Controls.Add(fixedText);
        State.Value("읽기값", delegate { return fixedText.Text; });
        Caption("암호", 10, 230);
        TextBox pw = new TextBox(); pw.SetBounds(90, 228, 170, 22); pw.PasswordChar = '*'; Controls.Add(pw);
        State.Value("암호 길이", delegate { return pw.Text.Length.ToString(); });

        // 여러 개 고르는 목록
        Caption("품목", 10, 264);
        ListBox many = new ListBox(); many.SelectionMode = SelectionMode.MultiExtended; many.SetBounds(90, 260, 170, 80);
        for (int i = 1; i <= 400; i++) many.Items.Add("품목 " + i.ToString("000"));
        Controls.Add(many);
        State.Value("품목", delegate { List<string> s = new List<string>(); foreach (object o in many.SelectedItems) s.Add(o.ToString()); return string.Join(",", s.ToArray()); });

        // 고르면 바로 실행되는 명령 목록
        Caption("작업", 290, 264);
        ListBox jobs = new ListBox(); jobs.SetBounds(370, 260, 170, 80); jobs.Items.AddRange(new object[] { "보기", "삭제", "버전 1.0", "버전 10" });
        jobs.SelectedIndexChanged += delegate { if (jobs.SelectedItem != null) State.Bump("작업 " + jobs.SelectedItem); };
        Controls.Add(jobs);

        // 고르면 3초 동안 멈춰서 일하는 콤보, 비슷한 글자뿐인 콤보
        Caption("기준", 10, 360);
        ComboBox slow = new ComboBox(); slow.DropDownStyle = ComboBoxStyle.DropDownList; slow.SetBounds(90, 356, 170, 24);
        slow.Items.AddRange(new object[] { "일별", "월별" });
        slow.SelectedIndexChanged += delegate { State.Bump("기준 바뀜"); System.Threading.Thread.Sleep(3000); };
        Controls.Add(slow);
        State.Value("기준", delegate { return slow.Text; });
        Caption("상태", 290, 360);
        ComboBox near = new ComboBox(); near.DropDownStyle = ComboBoxStyle.DropDownList; near.SetBounds(370, 356, 170, 24);
        near.Items.AddRange(new object[] { "001 대기", "002 미완료" });
        Controls.Add(near);
        State.Value("상태", delegate { return near.Text; });

        MenuStrip bar = new MenuStrip();
        bar.Dock = DockStyle.Bottom;
        ToolStripMenuItem direct = new ToolStripMenuItem("저장"); direct.Click += delegate { State.Bump("메뉴 저장"); };
        bar.Items.Add(direct); Controls.Add(bar);

        timer.Interval = 150; timer.Tick += delegate { State.Write(); }; timer.Start();
        State.Write();
    }
}

public class TrapWindow : WW.Window
{
    readonly System.Windows.Threading.DispatcherTimer timer = new System.Windows.Threading.DispatcherTimer();

    public TrapWindow()
    {
        Title = "함정 폼 (WPF)";
        Width = 460; Height = 420; Left = 140; Top = 110; WindowStartupLocation = WW.WindowStartupLocation.Manual;
        WC.DockPanel root = new WC.DockPanel();
        WC.Menu menu = new WC.Menu();
        foreach (string s in new string[] { "저장", "새로 고침" })
        {
            string name = s;
            WC.MenuItem m = new WC.MenuItem(); m.Header = name; m.Click += delegate { State.Bump("메뉴 " + name); };
            menu.Items.Add(m);
        }
        WC.DockPanel.SetDock(menu, WC.Dock.Top); root.Children.Add(menu);
        WC.StackPanel body = new WC.StackPanel(); body.Margin = new WW.Thickness(12); root.Children.Add(body);

        WC.TextBlock lab = new WC.TextBlock(); lab.Text = "암호"; body.Children.Add(lab);
        WC.PasswordBox pw = new WC.PasswordBox(); pw.Height = 24; pw.Name = "pw"; body.Children.Add(pw);
        State.Value("암호 길이", delegate { return pw.Password.Length.ToString(); });

        WC.Button ask = new WC.Button(); ask.Content = "물음 띄우기"; ask.Height = 28; ask.Margin = new WW.Thickness(0, 8, 0, 8);
        ask.Click += delegate { State.Bump("물음 띄우기"); State.Write(); WW.MessageBox.Show(this, "계속할까요? (가상)", "물음 (가상)", WW.MessageBoxButton.OKCancel); };
        body.Children.Add(ask);
        WC.Button off = new WC.Button(); off.Content = "꺼진 단추"; off.Height = 28; off.IsEnabled = false;
        off.Click += delegate { State.Bump("꺼진 단추"); };
        body.Children.Add(off);

        WC.ListBox jobs = new WC.ListBox(); jobs.Height = 70; jobs.Margin = new WW.Thickness(0, 8, 0, 8);
        System.Windows.Automation.AutomationProperties.SetName(jobs, "작업");
        jobs.Items.Add("보기"); jobs.Items.Add("삭제");
        jobs.SelectionChanged += delegate { if (jobs.SelectedItem != null) State.Bump("작업 " + jobs.SelectedItem); };
        body.Children.Add(jobs);

        if (State.path.Contains("multi"))  // 로그인 창 모양(글 칸 없음)과 나눠 시험한다
        {
            WC.TextBox memo = new WC.TextBox(); memo.Height = 80; memo.AcceptsReturn = true; memo.Text = "첫 줄";
            System.Windows.Automation.AutomationProperties.SetName(memo, "메모");
            body.Children.Add(memo);
            State.Value("메모", delegate { return memo.Text; });
        }
        Content = root;
        timer.Interval = TimeSpan.FromMilliseconds(150); timer.Tick += delegate { State.Write(); }; timer.Start();
        State.Write();
    }
}

static class Program
{
    [STAThread]
    static void Main(string[] args)
    {
        State.path = args.Length > 0 ? args[0] : "trap_state.json";
        if (args.Length > 1 && args[1] == "wpf") { new WW.Application().Run(new TrapWindow()); return; }
        Application.EnableVisualStyles();
        Application.Run(new TrapForm());
    }
}
