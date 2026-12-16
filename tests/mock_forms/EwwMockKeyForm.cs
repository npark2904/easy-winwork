// 단축키 모의 폼(윈폼, 표준 Win32 메뉴): 키 하나가 화면의 위험 동작에 묶여 있는 상황(5차 G9 검토 D). 모든 데이터는 가상이다.
//   EwwMockKeyForm.exe <상태.json>
// - 단추의 단축 글자: '삭제(&D)'(Alt+D), '조회(&R)'(Alt+R)
// - 표준 메뉴(MainMenu = Win32 HMENU)의 단축키 글: 파일 > 조회(F5), 저장(F9), 행 삭제(Ctrl+E). 메뉴 줄에 바로 실행되는 '끝내기(&X)'
// - 단추 글에 적힌 기능 키: '전송(F7)'
// - 글이 같은 '저장' 단추 둘, 창 제목을 바꾸는 '제목 바꾸기'
using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Windows.Forms;

static class State
{
    public static string path;
    static readonly Dictionary<string, int> clicks = new Dictionary<string, int>();

    public static void Bump(string name) { int n; clicks.TryGetValue(name, out n); clicks[name] = n + 1; Write(); }
    static string Q(string s) { return "\"" + (s ?? "").Replace("\\", "\\\\").Replace("\"", "\\\"") + "\""; }

    public static void Write()
    {
        StringBuilder b = new StringBuilder("{\"clicks\":{");
        string sep = "";
        foreach (KeyValuePair<string, int> p in clicks) { b.Append(sep + Q(p.Key) + ":" + p.Value); sep = ","; }
        b.Append("}}");
        try { File.WriteAllText(path + ".tmp", b.ToString(), new UTF8Encoding(false)); File.Copy(path + ".tmp", path, true); }
        catch (IOException) { }
    }
}

public class KeyForm : Form
{
    Button Make(string text, int x, int y, string name)
    {
        Button b = new Button(); b.Text = text; b.SetBounds(x, y, 110, 28);
        b.Click += delegate { State.Bump(name); };
        Controls.Add(b);
        return b;
    }

    MenuItem Item(string text, Shortcut key, string name)
    {
        MenuItem m = new MenuItem(text, delegate { State.Bump(name); }, key);
        m.ShowShortcut = true;
        return m;
    }

    public KeyForm()
    {
        Text = "단축키 폼 (가상)";
        ClientSize = new System.Drawing.Size(420, 150);
        MainMenu menu = new MainMenu();
        MenuItem file = new MenuItem("파일(&F)");
        file.MenuItems.Add(Item("조회(&Q)", Shortcut.F5, "메뉴 조회"));
        file.MenuItems.Add(Item("저장(&S)", Shortcut.F9, "메뉴 저장"));
        file.MenuItems.Add(Item("행 삭제", Shortcut.CtrlE, "메뉴 행 삭제"));
        menu.MenuItems.Add(file);
        menu.MenuItems.Add(new MenuItem("끝내기(&X)", delegate { State.Bump("메뉴 끝내기"); }));
        Menu = menu;
        Make("삭제(&D)", 10, 10, "삭제");
        Make("조회(&R)", 130, 10, "조회");
        Make("전송(F7)", 250, 10, "전송");
        Make("저장", 10, 100, "저장1");  // 글이 같은 단추 둘(Space가 어느 쪽을 누르는지 이름으로는 구별되지 않음)
        Make("저장", 130, 100, "저장2");
        Button rename = Make("제목 바꾸기", 250, 100, "제목 바꾸기");  // 창 제목을 바꾼다(다른 문서로 바뀐 것처럼)
        rename.Click += delegate { Text = "단축키 폼 (가상) - 다른 문서"; };
        TextBox memo = new TextBox(); memo.SetBounds(10, 60, 220, 22); memo.Text = "메모"; Controls.Add(memo);
        State.Write();
    }
}

static class Program
{
    [STAThread]
    static void Main(string[] args)
    {
        State.path = args.Length > 0 ? args[0] : "key_state.json";
        Application.EnableVisualStyles();
        Application.Run(new KeyForm());
    }
}
