// 통로 모의 폼(5차 G10): 넣는 통로(창 메시지·접근성 값 쓰기·실제 입력)마다 받는 것이 다른 칸. 모든 데이터는 가상이다.
//   EwwMockChannelForm.exe <상태.json> [wpf]
// 윈폼 쪽: 실제 키를 누르지 않고 온 글자 메시지를 버리는 칸(값 쓰기는 받음), 값 쓰기까지 버리는 칸, 세 글자까지만 받는 칸, 보통 칸,
//          대문자로 바꾸는 칸, 숫자 아닌 글을 이전 값으로 되돌리는 칸, 글자를 받으면 조회 창을 띄우고 칸은 그대로 두는 칸,
//          도구 모음의 '도장' 단추(창이 없는 접근성 항목: 접근성 누르기와 창 메시지 클릭이 모두 통한다).
// WPF 쪽(wpf): 보통 단추, 값 쓰기를 받는 척만 하는 칸, 보통 칸.
using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Windows.Forms;
using WA = System.Windows.Automation;
using WAP = System.Windows.Automation.Peers;
using WPR = System.Windows.Automation.Provider;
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

// 실제 키보드로 친 글자만 받는 칸: 키 누름(WM_KEYDOWN) 없이 온 글자 메시지(WM_CHAR)는 버린다.
// sealedText면 값 쓰기(WM_SETTEXT)도 버린다(접근성 값 쓰기도 이 메시지로 온다).
public class KeyOnlyBox : TextBox
{
    bool keyed;
    public bool sealedText;
    public int chars;  // 받아들인 글자 메시지 수(시험 판정용)

    protected override void WndProc(ref Message m)
    {
        if (m.Msg == 0x0100) keyed = true;
        else if (m.Msg == 0x0102) { if (!keyed) return; chars++; }
        else if (m.Msg == 0x000C && sealedText) { m.Result = (IntPtr)1; return; }
        base.WndProc(ref m);
        if (m.Msg == 0x0101) keyed = false;
    }
}

public class ChannelForm : Form
{
    readonly Timer timer = new Timer();

    void Caption(string text, int y) { Label l = new Label(); l.Text = text; l.SetBounds(10, y + 2, 80, 20); Controls.Add(l); }

    public ChannelForm()
    {
        Text = "통로 폼 (윈폼)";
        StartPosition = FormStartPosition.Manual; SetBounds(140, 100, 420, 420);

        Caption("막힌칸", 10);
        KeyOnlyBox keyOnly = new KeyOnlyBox(); keyOnly.SetBounds(100, 10, 200, 22); Controls.Add(keyOnly);
        State.Value("막힌칸", delegate { return keyOnly.Text; });
        State.Value("막힌칸 글자", delegate { return keyOnly.chars.ToString(); });

        Caption("잠긴칸", 40);
        KeyOnlyBox sealedBox = new KeyOnlyBox(); sealedBox.SetBounds(100, 40, 200, 22); sealedBox.Text = "처음"; Controls.Add(sealedBox);
        sealedBox.sealedText = true;
        State.Value("잠긴칸", delegate { return sealedBox.Text; });

        Caption("세글자", 70);
        TextBox three = new TextBox(); three.SetBounds(100, 70, 200, 22); three.MaxLength = 3; Controls.Add(three);
        State.Value("세글자", delegate { return three.Text; });

        Caption("보통칸", 100);
        TextBox plain = new TextBox(); plain.SetBounds(100, 100, 200, 22); Controls.Add(plain);
        State.Value("보통칸", delegate { return plain.Text; });

        Caption("대문자칸", 130);
        TextBox upper = new TextBox(); upper.SetBounds(100, 130, 200, 22); upper.CharacterCasing = CharacterCasing.Upper; upper.Text = "ABC";
        Controls.Add(upper);
        State.Value("대문자칸", delegate { return upper.Text; });

        Caption("숫자칸", 160);
        TextBox digits = new TextBox(); digits.SetBounds(100, 160, 200, 22); digits.Text = "100"; Controls.Add(digits);
        string good = "100";
        digits.TextChanged += delegate {
            foreach (char ch in digits.Text) if (ch < '0' || ch > '9') { digits.Text = good; digits.SelectionStart = good.Length; return; }
            good = digits.Text;
        };
        State.Value("숫자칸", delegate { return digits.Text; });

        Caption("조회칸", 190);
        TextBox lookup = new TextBox(); lookup.SetBounds(100, 190, 200, 22); lookup.Text = "처음"; Controls.Add(lookup);
        bool asked = false;
        lookup.KeyPress += delegate(object o, KeyPressEventArgs e) {
            e.Handled = true;  // 칸에는 넣지 않고 조회 창에서 고르게 한다(창은 한 번만 띄운다)
            if (asked) return;
            asked = true;
            State.Bump("조회 창");
            BeginInvoke((MethodInvoker)delegate {
                Form pop = new Form(); pop.Text = "조회 창"; pop.StartPosition = FormStartPosition.Manual; pop.SetBounds(200, 160, 260, 160);
                pop.Show(this);
            });
        };
        State.Value("조회칸", delegate { return lookup.Text; });

        ToolStrip bar = new ToolStrip(); bar.Dock = DockStyle.Bottom;
        ToolStripButton stamp = new ToolStripButton("도장"); stamp.Click += delegate { State.Bump("도장"); };
        bar.Items.Add(stamp); Controls.Add(bar);

        timer.Interval = 150; timer.Tick += delegate { State.Write(); }; timer.Start();
        State.Write();
    }
}

// 값 쓰기를 받는 척만 하는 칸: 접근성의 값 쓰기는 아무것도 바꾸지 않는다(키보드로는 들어간다).
public class DeafBox : WC.TextBox
{
    protected override WAP.AutomationPeer OnCreateAutomationPeer() { return new DeafPeer(this); }
}

public class DeafPeer : WAP.TextBoxAutomationPeer
{
    public DeafPeer(DeafBox owner) : base(owner) { }
    public override object GetPattern(WAP.PatternInterface p)
    {
        if (p == WAP.PatternInterface.Value) return new DeafValue((WC.TextBox)Owner);
        return base.GetPattern(p);
    }
}

public class DeafValue : WPR.IValueProvider
{
    readonly WC.TextBox box;
    public DeafValue(WC.TextBox b) { box = b; }
    public bool IsReadOnly { get { return false; } }
    public string Value { get { return box.Text; } }
    public void SetValue(string value) { State.Bump("값 쓰기 시도"); }
}

public class ChannelWindow : WW.Window
{
    readonly System.Windows.Threading.DispatcherTimer timer = new System.Windows.Threading.DispatcherTimer();

    public ChannelWindow()
    {
        Title = "통로 폼 (WPF)";
        Width = 420; Height = 360; Left = 160; Top = 120; WindowStartupLocation = WW.WindowStartupLocation.Manual;
        WC.StackPanel body = new WC.StackPanel(); body.Margin = new WW.Thickness(12);

        WC.Button ok = new WC.Button(); ok.Content = "확인"; ok.Height = 28; ok.Margin = new WW.Thickness(0, 8, 0, 8);
        ok.Click += delegate { State.Bump("확인"); };
        body.Children.Add(ok);

        WC.TextBlock l1 = new WC.TextBlock(); l1.Text = "막힌값"; body.Children.Add(l1);
        DeafBox deaf = new DeafBox(); deaf.Height = 24; deaf.Text = "그대로";
        WA.AutomationProperties.SetName(deaf, "막힌값");
        body.Children.Add(deaf);
        State.Value("막힌값", delegate { return deaf.Text; });

        WC.TextBlock l2 = new WC.TextBlock(); l2.Text = "보통값"; l2.Margin = new WW.Thickness(0, 8, 0, 0); body.Children.Add(l2);
        WC.TextBox plain = new WC.TextBox(); plain.Height = 24;
        WA.AutomationProperties.SetName(plain, "보통값");
        body.Children.Add(plain);
        State.Value("보통값", delegate { return plain.Text; });

        Content = body;
        timer.Interval = TimeSpan.FromMilliseconds(150); timer.Tick += delegate { State.Write(); }; timer.Start();
        State.Write();
    }
}

static class Program
{
    [STAThread]
    static void Main(string[] args)
    {
        State.path = args.Length > 0 ? args[0] : "channel_state.json";
        if (args.Length > 1 && args[1] == "wpf") { new WW.Application().Run(new ChannelWindow()); return; }
        Application.EnableVisualStyles();
        Application.Run(new ChannelForm());
    }
}
