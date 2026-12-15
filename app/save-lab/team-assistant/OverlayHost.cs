// Independent WPF rendering host. Uses the same text geometry as SteamP2PInfo.
using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Shapes;
using System.Windows.Threading;
using System.Runtime.InteropServices;

namespace NightreignFloating {
// Adjacent text runs: only the four trailing metrics use table columns.
class CompactLine : Panel {
 readonly List<double> widths=new List<double>();
 static double NaturalWidth(FrameworkElement child) {
  var text=child as OverlayTextBlock;
  if(text!=null)return Math.Ceiling(text.NaturalWidth)+text.Margin.Left+text.Margin.Right;
  var border=child as Border;
  if(border!=null){var inner=border.Child as OverlayTextBlock;if(inner!=null)return Math.Ceiling(inner.NaturalWidth)+inner.Margin.Left+inner.Margin.Right+border.Padding.Left+border.Padding.Right+border.BorderThickness.Left+border.BorderThickness.Right+border.Margin.Left+border.Margin.Right;}
  return child.DesiredSize.Width;
 }
 protected override Size MeasureOverride(Size available){
  widths.Clear();double total=0,height=0;
  foreach(FrameworkElement child in InternalChildren){child.Measure(new Size(double.PositiveInfinity,available.Height));double natural=NaturalWidth(child);widths.Add(natural);total+=natural;height=Math.Max(height,child.DesiredSize.Height);}
  double excess=Double.IsInfinity(available.Width)?0:Math.Max(0,total-available.Width);
  // Reduce notes/styles before nicknames, then other labels only as a last resort.
  for(int pass=0;pass<3&&excess>.1;pass++){
   for(int i=widths.Count-1;i>=0&&excess>.1;i--){
    object rank=((FrameworkElement)InternalChildren[i]).Tag;
    if(pass<2&&!Object.Equals(rank,pass))continue;
    double cut=Math.Min(excess,Math.Max(0,widths[i]-(pass==2?12:26)));
    widths[i]-=cut;excess-=cut;
   }
  }
  total=0;for(int i=0;i<widths.Count;i++){InternalChildren[i].Measure(new Size(Math.Max(1,widths[i]),available.Height));total+=widths[i];}
  return new Size(Double.IsInfinity(available.Width)?total:Math.Min(total,available.Width),height);
 }
 protected override Size ArrangeOverride(Size finalSize){
  double total=0;foreach(double width in widths)total+=width;double x=0;
  for(int i=0;i<InternalChildren.Count;i++){InternalChildren[i].Arrange(new Rect(x,0,Math.Max(1,widths[i]),finalSize.Height));x+=widths[i];}return finalSize;
 }
}
class OverlayHost : Window {
 static readonly JavaScriptSerializer Json = new JavaScriptSerializer();
 static readonly object OutputLock = new object();
 bool wantedVisible = true; bool positioned = false;bool dragging=false;
 double preferredTop=24;
 double rightGap=32,leftGap=0;
 Rect workArea=SystemParameters.WorkArea;
 Dictionary<string,object> deferredRender;
 Dictionary<string,object> lastRender;
 FrameworkElement detailsTarget;
 readonly List<FrameworkElement> clickTargets=new List<FrameworkElement>();
 bool outline;double outlineWidth=.35;
 [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr hWnd);
 [DllImport("user32.dll")] static extern bool AllowSetForegroundWindow(int dwProcessId);
 public OverlayHost() {
  Title="黑夜君临 · 队友信息"; WindowStyle=WindowStyle.None; ResizeMode=ResizeMode.NoResize;
  AllowsTransparency=true; Background=Brushes.Transparent; Topmost=true; ShowInTaskbar=false; ShowActivated=false;
  SizeToContent=SizeToContent.Height; UseLayoutRounding=true; SnapsToDevicePixels=true;
  SourceInitialized += delegate { HwndSource.FromHwnd(new WindowInteropHelper(this).Handle).AddHook(WindowMessage); };
  SizeChanged+=delegate {if(positioned&&!dragging)FitBounds();};
 }
 IntPtr WindowMessage(IntPtr hwnd,int message,IntPtr wParam,IntPtr lParam,ref bool handled) {
  if(message==0x0084) { // Native caption dragging also works without activating the game overlay.
   long packed=lParam.ToInt64();var point=PointFromScreen(new Point((short)(packed&65535),(short)((packed>>16)&65535)));
   if(IsDetailsAt(point))return IntPtr.Zero;
   handled=true;return new IntPtr(2); // HTCAPTION
  }
  if(message==0x0231)dragging=true;
  if(message==0x0232) {
   workArea=ScreenArea(null);Width=Math.Min(Width,workArea.Width);dragging=false;
   Left=Math.Max(workArea.Left,Math.Min(Left,workArea.Right-Width));
   leftGap=Left-workArea.Left;rightGap=workArea.Right-Left-Width;
   preferredTop=Top;FitBounds();preferredTop=Top;
   Emit(new {type="moved",x=(int)Math.Round(Left),y=(int)Math.Round(Top),anchorRight=false,leftMargin=(int)Math.Round(leftGap),rightMargin=(int)Math.Round(rightGap)});
   var pending=deferredRender??lastRender;deferredRender=null;if(pending!=null)Render(pending);
  }
  return IntPtr.Zero;
 }
 Rect ScreenArea(Dictionary<string,object> data) {
  IntPtr handle=new WindowInteropHelper(this).Handle;
  double sx=System.Windows.Forms.Screen.PrimaryScreen.Bounds.Width/Math.Max(1,SystemParameters.PrimaryScreenWidth);
  double sy=System.Windows.Forms.Screen.PrimaryScreen.Bounds.Height/Math.Max(1,SystemParameters.PrimaryScreenHeight);
  var source=PresentationSource.FromVisual(this);
  if(source!=null&&source.CompositionTarget!=null){var matrix=source.CompositionTarget.TransformToDevice;sx=matrix.M11;sy=matrix.M22;}
  var screen=handle!=IntPtr.Zero?System.Windows.Forms.Screen.FromHandle(handle):System.Windows.Forms.Screen.FromPoint(new System.Drawing.Point((int)((positioned?Left:data==null?100:Number(data,"x",100))*sx),(int)((positioned?Top:data==null?24:Number(data,"y",24))*sy)));
  var area=screen.WorkingArea;return new Rect(area.Left/sx,area.Top/sy,area.Width/sx,area.Height/sy);
 }
 static double LeftAt(Rect area,double width,double gap) {
  return Math.Max(area.Left,Math.Min(area.Left+gap,area.Right-width));
 }
 void FitBounds() {
  Left=LeftAt(workArea,Width,leftGap);
  double height=ActualHeight>0?ActualHeight:0;
  Top=Math.Max(workArea.Top,Math.Min(preferredTop,Math.Max(workArea.Top,workArea.Bottom-height)));
 }
 bool IsDetailsAt(Point point) {
  if(Content==null)return false;
  foreach(var target in clickTargets){Point origin=target.TranslatePoint(new Point(0,0),(UIElement)Content);if(new Rect(origin,new Size(target.ActualWidth,target.ActualHeight)).Contains(point))return true;}
  return false;
 }
 static void Emit(object value) { lock(OutputLock) { Console.WriteLine(Json.Serialize(value)); Console.Out.Flush(); } }
 static object Get(Dictionary<string,object> d,string key,object fallback) { object v;return d.TryGetValue(key,out v)?v:fallback; }
 static double Number(Dictionary<string,object> d,string key,double fallback) { try {return Convert.ToDouble(Get(d,key,fallback),CultureInfo.InvariantCulture);}catch{return fallback;} }
 static bool Flag(Dictionary<string,object> d,string key,bool fallback) { try{return Convert.ToBoolean(Get(d,key,fallback));}catch{return fallback;} }
 static Brush Color(string value) {return new SolidColorBrush((System.Windows.Media.Color)ColorConverter.ConvertFromString(value));}
 static double Alpha(Dictionary<string,object> settings,string key,double fallback) {return Math.Max(0,Math.Min(1,Number(settings,key,fallback)));}
 OverlayTextBlock Text(string value,double size,double alpha) {
  return new OverlayTextBlock {Text=value,Typeface="Segoe UI, "+size.ToString(CultureInfo.InvariantCulture)+"pt",Fill=Brushes.White,Stroke=outline?Brushes.Black:Brushes.Transparent,StrokeThickness=outline?outlineWidth:0,TextTrimming=TextTrimming.CharacterEllipsis,TextWrapping=TextWrapping.NoWrap,Opacity=alpha,Margin=new Thickness(4,0,4,0),VerticalAlignment=VerticalAlignment.Center};
 }
 static double TextWidth(string text,double size) {
  return new FormattedText(text,CultureInfo.InvariantCulture,FlowDirection.LeftToRight,new Typeface("Segoe UI"),size,Brushes.White,1).WidthIncludingTrailingWhitespace;
 }
 // The overlay is a separate topmost process. A Windows click activates it,
 // not the ArchiveHost WebView window. Grant the foreground handoff before
 // asking the assistant to open the main page.
 void GrantForeground() {
  try {
   Activate();
   SetForegroundWindow(new WindowInteropHelper(this).Handle);
   AllowSetForegroundWindow(-1);
  } catch(Exception) {}
 }
 Border Click(OverlayTextBlock text,object message,bool opensMain=false) {
  var box=new Border{Child=text,Background=new SolidColorBrush(System.Windows.Media.Color.FromArgb(1,17,27,38)),Cursor=Cursors.Hand,Focusable=false,ToolTip=text.Text};clickTargets.Add(box);
  box.MouseLeftButtonDown+=delegate(object sender,MouseButtonEventArgs e){e.Handled=true;};
  box.MouseLeftButtonUp+=delegate(object sender,MouseButtonEventArgs e){e.Handled=true;if(opensMain)GrantForeground();Emit(message);};return box;
 }
 public void Render(Dictionary<string,object> data) {
  if(dragging){deferredRender=data;return;}
  lastRender=data;
  var settings=Get(data,"settings",new Dictionary<string,object>()) as Dictionary<string,object>;
  if(settings==null)settings=new Dictionary<string,object>();outline=Flag(settings,"overlayOutline",false);outlineWidth=Math.Max(0,Math.Min(2,Number(settings,"overlayOutlineWidth",.35)));clickTargets.Clear();
  workArea=ScreenArea(data);
  // Restore the dragged top-left corner, including old right-anchored settings.
  // Later renders may contain stale preferences while the move is being saved.
  if(!positioned){
   double initial=workArea.Left+Math.Min(Flag(data,"showDetails",true)?1142:1226,Math.Max(0,workArea.Width-310));
   if(!Flag(settings,"overlayInitial",false))initial=Number(data,"x",initial);
   leftGap=Math.Max(0,Number(settings,"overlayLeftMargin",initial-workArea.Left));
   if(leftGap>workArea.Width-110)leftGap=Math.Max(0,workArea.Width-Number(data,"maxWidth",760)-32);
   preferredTop=Flag(settings,"overlayInitial",false)?workArea.Top+(Flag(data,"showDetails",true)?0:150):Number(data,"y",24);
  }
  var rows=Get(data,"rows",new object[0]) as IEnumerable;
  var people=new List<object[]>();if(rows!=null)foreach(var row in rows){var a=row as object[];if(a!=null&&a.Length>=3)people.Add(a);}
  string title=Convert.ToString(Get(data,"title","最近一场"));
  double font=Math.Max(10,Math.Min(32,Number(settings,"overlayFontSize",20.25)));
  double second=Math.Max(10,font-2),textAlpha=Alpha(settings,"overlayTextOpacity",1),barAlpha=Alpha(settings,"overlayBarOpacity",1),bgAlpha=Alpha(settings,"overlayBackgroundOpacity",.35);
  var metricWidths=new Dictionary<string,double>();var metricOrder=new List<string>();
  double maxFirst=0,maxSummary=0,maxCe=0;
  foreach(var a in people){
   var meta=a.Length>4?a[4] as Dictionary<string,object>:null;
   string badge=meta==null?"":Convert.ToString(Get(meta,"badge",""));
   double badgeWidth=badge.Length==0?0:TextWidth(badge,font)+12;
   maxCe=Math.Max(maxCe,badgeWidth);
   double firstWidth=TextWidth(Convert.ToString(a[1]),font)+18;maxFirst=Math.Max(maxFirst,firstWidth);
   double summaryWidth=meta==null?TextWidth(Convert.ToString(a[2]),second):0;
   if(meta!=null)foreach(Dictionary<string,object> part in (IEnumerable)Get(meta,"parts",new object[0]))summaryWidth+=TextWidth(Convert.ToString(Get(part,"text","")),second)+10;
   maxSummary=Math.Max(maxSummary,summaryWidth);
   if(meta!=null){
    foreach(Dictionary<string,object> metric in (IEnumerable)Get(meta,"metrics",new object[0])){
     if(String.IsNullOrWhiteSpace(Convert.ToString(Get(metric,"text",""))))continue;
     string key=Convert.ToString(metric["key"]);if(!metricWidths.ContainsKey(key)){metricWidths[key]=0;metricOrder.Add(key);}
     metricWidths[key]=Math.Max(metricWidths[key],Math.Ceiling(TextWidth(Convert.ToString(metric["text"]),second))+16);
    }
   }
  }
  string[] order={"playtime","etwPing","quality"};
  metricOrder.Sort((a,b)=>Array.IndexOf(order,a).CompareTo(Array.IndexOf(order,b)));
  double metricTotal=0;foreach(var value in metricWidths.Values)metricTotal+=value;
  double required=Math.Max(TextWidth(title,14)+36,Math.Max(maxFirst+metricTotal,maxSummary)+24);
  double minimum=Math.Min(110,workArea.Width),space=Math.Max(minimum,workArea.Width-leftGap);
  Width=Math.Min(Math.Min(Math.Max(minimum,Number(data,"maxWidth",760)),space),Math.Max(minimum,required));
  // Preserve trailing numbers within narrow windows, then shorten the left text.
  double metricFont=second,budget=Math.Max(1,Width-16-Math.Min(maxFirst,Math.Max(94,maxCe+36)));
  if(metricTotal>budget&&metricOrder.Count>0){
   double fixedSpace=12*metricOrder.Count,ratio=Math.Max(.01,(budget-fixedSpace)/Math.Max(1,metricTotal-fixedSpace));
   metricFont=second*ratio;
   foreach(string key in metricOrder)metricWidths[key]=12+(metricWidths[key]-12)*ratio;
  }
  metricTotal=0;foreach(var value in metricWidths.Values)metricTotal+=value;
  var panel=new StackPanel{Margin=new Thickness(4,3,4,4)};
  var background=new Border{Background=new SolidColorBrush(System.Windows.Media.Color.FromArgb((byte)Math.Round(bgAlpha*255),17,27,38)),Child=panel};
  var header=new Grid{Margin=new Thickness(3,0,3,3),Background=new SolidColorBrush(System.Windows.Media.Color.FromArgb(1,17,27,38)),Cursor=Cursors.SizeAll};
  var heading=Text(title,14,textAlpha);heading.HorizontalAlignment=HorizontalAlignment.Left;heading.TextTrimming=TextTrimming.None;
  bool showDetails=Flag(data,"showDetails",true);detailsTarget=null;
  if(showDetails){var link=Click(heading,new{type="details"},true);link.HorizontalAlignment=HorizontalAlignment.Left;detailsTarget=link;header.Children.Add(link);}else header.Children.Add(heading);
  panel.Children.Add(header);
  foreach(var a in people){
   int roster=0;try{roster=Convert.ToInt32(a[0]);}catch{}
   var card=new Grid{Margin=new Thickness(3,2,3,2)};card.ColumnDefinitions.Add(new ColumnDefinition{Width=new GridLength(2)});card.ColumnDefinitions.Add(new ColumnDefinition());card.RowDefinitions.Add(new RowDefinition{Height=GridLength.Auto});card.RowDefinitions.Add(new RowDefinition{Height=GridLength.Auto});
   foreach(var key in metricOrder)card.ColumnDefinitions.Add(new ColumnDefinition{Width=new GridLength(metricWidths[key])});
   card.ColumnDefinitions.Add(new ColumnDefinition{Width=new GridLength(1,GridUnitType.Star)});
   string color=roster==1?"#62b8ef":roster==2?"#8fbd71":roster==3?"#e87973":"#748497";
   var stripe=new Rectangle{Fill=Color(color),Opacity=barAlpha,Margin=new Thickness(0,3,0,3)};Grid.SetRowSpan(stripe,2);card.Children.Add(stripe);
   var lines=new StackPanel{Margin=new Thickness(5,0,0,0),ClipToBounds=true};
   var meta=a.Length>4?a[4] as Dictionary<string,object>:null;
   string all=Convert.ToString(a[1]),badge=meta==null?"":Convert.ToString(Get(meta,"badge",""));
   string style=badge.Length>0&&all.EndsWith(badge)?all.Substring(0,all.Length-badge.Length).TrimEnd(' ','·'):all;
   var first=new CompactLine{ClipToBounds=true};
   if(style.Length>0){var t=Text(style,font,textAlpha);t.Tag=0;t.ToolTip=style;first.Children.Add(t);}
   if(badge.Length>0)first.Children.Add(Text(badge,font,textAlpha));
   lines.Children.Add(first);
   card.ColumnDefinitions[1].Width=new GridLength(Math.Max(1,Math.Min(maxFirst,Width-16-metricTotal)));
   if(meta==null)lines.Children.Add(Text(Convert.ToString(a[2]),second,textAlpha));
   else {
    var summary=new CompactLine{ClipToBounds=true};
    foreach(Dictionary<string,object> part in (IEnumerable)Get(meta,"parts",new object[0])){
     string value=Convert.ToString(Get(part,"text",""));string action=Convert.ToString(Get(part,"action",""));
     var text=Text(value,second,textAlpha);text.ToolTip=value;
     FrameworkElement element=text;
     if(action=="steam"||action=="encounters")element=Click(text,new{type="action",action=action,steamId=Convert.ToString(Get(part,"steamId",""))},action=="encounters");
     element.Tag=Convert.ToString(Get(part,"kind",""))=="note"?0:action=="steam"?1:2;summary.Children.Add(element);
    }
    summary.Margin=new Thickness(5,0,0,0);summary.VerticalAlignment=VerticalAlignment.Top;
     Grid.SetRow(summary,1);Grid.SetColumn(summary,1);Grid.SetColumnSpan(summary,metricOrder.Count+2);card.Children.Add(summary);
    foreach(Dictionary<string,object> metric in (IEnumerable)Get(meta,"metrics",new object[0])){
     if(!metricWidths.ContainsKey(Convert.ToString(metric["key"])))continue;
     var cell=Text(Convert.ToString(metric["text"]),metricFont,textAlpha);cell.Fill=Color(Convert.ToString(Get(metric,"color","#ffffff")));cell.VerticalAlignment=VerticalAlignment.Center;cell.Width=Math.Max(1,metricWidths[Convert.ToString(metric["key"])]-8);cell.TextAlignment=TextAlignment.Right;cell.TextTrimming=TextTrimming.None;cell.ToolTip=Convert.ToString(Get(metric,"label",""))+" "+Convert.ToString(metric["text"]);
     Grid.SetColumn(cell,metricOrder.IndexOf(Convert.ToString(metric["key"]))+2);card.Children.Add(cell);
    }
   }
   Grid.SetColumn(lines,1);card.Children.Add(lines);panel.Children.Add(card);
  }
  Content=background;
  positioned=true;
  FitBounds();
  wantedVisible=Flag(data,"visible",wantedVisible);if(wantedVisible&&!IsVisible)Show();if(!wantedVisible&&IsVisible)Hide();
  if(data.ContainsKey("eventAt") && wantedVisible) {
   var sent=data["sent"];var eventAt=data["eventAt"];
   Dispatcher.BeginInvoke(System.Windows.Threading.DispatcherPriority.Loaded,new Action(delegate {
    Emit(new{type="sync-ready",sent=sent,eventAt=eventAt});
   }));
  }
  Emit(new{type="rendered",width=Width,height=ActualHeight,x=Left,y=Top,fontSize=font,renderer="SteamP2PInfo WPF text geometry"});
 }
 public void Command(Dictionary<string,object> data) {
  string command=Convert.ToString(Get(data,"command","render"));
  if(command=="close"){Close();return;}
  if(command=="visibility"){wantedVisible=Flag(data,"visible",true);if(wantedVisible)Show();else Hide();return;}
  Render(data);
 }
 static void LayoutContent(Window window) {
  var content=(FrameworkElement)window.Content;
  content.Measure(new Size(window.Width,1000));content.Arrange(new Rect(0,0,window.Width,content.DesiredSize.Height));content.UpdateLayout();
 }
 static CompactLine CardSummary(Window window,int cardIndex) {
  var panel=(StackPanel)((Border)window.Content).Child;
  if(panel==null||panel.Children.Count<=cardIndex)return null;
  var card=panel.Children[cardIndex] as Grid;if(card==null)return null;
  foreach(UIElement item in card.Children){var line=item as CompactLine;if(line!=null)return line;}
  return null;
 }
 static void SavePng(FrameworkElement content,double width,double height,string path) {
  if(String.IsNullOrEmpty(path))return;
  var bmp=new RenderTargetBitmap((int)Math.Ceiling(width),(int)Math.Ceiling(height),96,96,PixelFormats.Pbgra32);bmp.Render(content);
  var encoder=new PngBitmapEncoder();encoder.Frames.Add(BitmapFrame.Create(bmp));using(var output=File.Create(path))encoder.Save(output);
 }
 static int SelfTest(string dest) {
  var window=new OverlayHost();
  var command=new Dictionary<string,object> {{"title","进行中对局"},{"visible",false},{"maxWidth",700},{"rows",new object[]{new object[]{1,"战技追 · 完美CE","Steam：测试账号 · 同场 8 次 · 很团队",false},new object[]{3,"兽爪蜗","Steam：P2P 字体与描边测试",false}}},{"settings",new Dictionary<string,object>{{"overlayBackgroundOpacity",0},{"overlayTextOpacity",1},{"overlayBarOpacity",.5},{"overlayOutline",true}}}};
  command["rows"]=Json.DeserializeObject(@"[[1,""垃圾王战技执 · 完美CE"","""",false,{""badge"":""完美CE"",""parts"":[{""text"":""WhiteFox"",""action"":""steam"",""steamId"":""76561198000000001""},{""text"":""同场 8 次"",""action"":""encounters"",""steamId"":""76561198000000001""},{""kind"":""note"",""text"":""大佬，很团队的玩家标注，专门写得很长很长很长""}],""metrics"":[{""key"":""playtime"",""text"":""1234.5h""},{""key"":""etwPing"",""text"":""45"",""color"":""#00bfff""},{""key"":""quality"",""text"":""0.94"",""color"":""#ffffff""}]}],[3,""兽爪蜗"","""",false,{""parts"":[{""text"":""Another player"",""action"":""steam"",""steamId"":""76561198000000002""},{""text"":""非法CE""}],""metrics"":[{""key"":""playtime"",""text"":""""},{""key"":""etwPing"",""text"":""210"",""color"":""#cd5c5c""},{""key"":""quality"",""text"":""0.80"",""color"":""#ffffff""}]}]]");
  string completeRows=Json.Serialize(command["rows"]);
  window.Render(command);var content=(FrameworkElement)window.Content;content.Measure(new Size(window.Width,1000));content.Arrange(new Rect(0,0,window.Width,content.DesiredSize.Height));content.UpdateLayout();
  if(((Border)content).Background.Opacity!=1||((SolidColorBrush)((Border)content).Background).Color.A!=0)throw new Exception("Background alpha test failed");
  var testPanel=(StackPanel)((Border)content).Child;var testHeader=(Grid)testPanel.Children[0];
  if(!(testHeader.Children[0] is Border))throw new Exception("Title must be clickable plain text");
  var detailsElement=(FrameworkElement)testHeader.Children[0];
  if(window.clickTargets.Exists(t=>((SolidColorBrush)((Border)t).Background).Color.A==0))throw new Exception("Transparent links cannot receive clicks between glyphs");
  if(!window.IsDetailsAt(detailsElement.TranslatePoint(new Point(detailsElement.ActualWidth/2,detailsElement.ActualHeight/2),content)))throw new Exception("Title must remain clickable");
  var headingText=(OverlayTextBlock)((Border)testHeader.Children[0]).Child;
  if(headingText.StrokeThickness!=.35)throw new Exception("Outline must be thin P2P geometry");
  if(headingText.Opacity!=1)throw new Exception("Text opacity test failed");
  var testCard=(Grid)testPanel.Children[1];if(((UIElement)testCard.Children[0]).Opacity!=.5)throw new Exception("Color bar opacity test failed");
  var secondCard=(Grid)testPanel.Children[2];
  if(testCard.ColumnDefinitions.Count!=6||window.clickTargets.Count!=4)throw new Exception("Metric columns and click targets missing");
  for(int i=2;i<5;i++)if(testCard.ColumnDefinitions[i].Width!=secondCard.ColumnDefinitions[i].Width)throw new Exception("Metric columns must align");
  if(!(((Rectangle)testCard.Children[0]).Fill is SolidColorBrush)||((SolidColorBrush)((Rectangle)testCard.Children[0]).Fill).Color!=((SolidColorBrush)Color("#62b8ef")).Color)throw new Exception("Roster 1 color bar regressed");
  if(!(((Rectangle)secondCard.Children[0]).Fill is SolidColorBrush)||((SolidColorBrush)((Rectangle)secondCard.Children[0]).Fill).Color!=((SolidColorBrush)Color("#e87973")).Color)throw new Exception("Roster 3 color bar regressed");
  CompactLine summary=null;foreach(UIElement item in testCard.Children){summary=item as CompactLine;if(summary!=null)break;}
  if(summary==null||Grid.GetRow(summary)!=1||Grid.GetColumnSpan(summary)!=5)throw new Exception("Summary must use the free area under metric columns");
  if(Grid.GetRowSpan((UIElement)testCard.Children[0])!=2)throw new Exception("Color bar must span both text rows");
  if(!( ((StackPanel)testCard.Children[testCard.Children.Count-1]).Children[0] is CompactLine))throw new Exception("Missing compact first row");
  if(!String.IsNullOrEmpty(dest))SavePng(content,window.Width,content.ActualHeight,dest);
  double fullWidth=window.Width;
  foreach(object[] row in (IEnumerable)command["rows"])
   foreach(Dictionary<string,object> metric in (IEnumerable)((Dictionary<string,object>)row[4])["metrics"])metric["text"]="";
  window.Render(command);
  var emptyMetricsCard=(Grid)((StackPanel)((Border)window.Content).Child).Children[1];
  if(emptyMetricsCard.ColumnDefinitions.Count!=3||window.Width>fullWidth+.1)throw new Exception("Unknown metric columns must disappear and release width");
  command["showDetails"]=false;window.Render(command);
  var compactHeader=(Grid)((StackPanel)((Border)window.Content).Child).Children[0];
  if(compactHeader.Children.Count!=1||window.detailsTarget!=null)throw new Exception("Listener overlay must omit redundant details");
  var anchorSettings=(Dictionary<string,object>)command["settings"];anchorSettings["overlayAnchorRight"]=true;anchorSettings["overlayRightMargin"]=32;
  window.Render(command);double pinnedLeft=window.Left;
  command["rows"]=new object[0];command["title"]="短内容";window.Render(command);
  if(Math.Abs(window.Left-pinnedLeft)>.1)throw new Exception("Shortening moved the left edge");
  var restored=new OverlayHost();anchorSettings["overlayRightMargin"]=120;command["y"]=58;
  anchorSettings["overlayLeftMargin"]=SystemParameters.WorkArea.Width-430;
  restored.Render(command);double savedLeft=restored.workArea.Right-430;
  command["rows"]=Json.DeserializeObject(completeRows);restored.Render(command);
  if(Math.Abs(restored.Left-savedLeft)>.1||Math.Abs(restored.Top-58)>.1||restored.Left+restored.Width>restored.workArea.Right+.1)throw new Exception("Restore top-left and limit growth at screen edge");
  restored.Close();window.Render(command);
  command["maxWidth"]=320;window.Render(command);
  var narrow=(Grid)((StackPanel)((Border)window.Content).Child).Children[1];double columns=0;
  for(int i=2;i<narrow.ColumnDefinitions.Count;i++)columns+=narrow.ColumnDefinitions[i].Width.Value;
  if(columns>window.Width-100)throw new Exception("Metrics must fit narrow windows");
  foreach(UIElement item in narrow.Children){var cell=item as OverlayTextBlock;if(cell==null)continue;
   using(var face=(System.Drawing.Font)System.ComponentModel.TypeDescriptor.GetConverter(typeof(System.Drawing.Font)).ConvertFromInvariantString(cell.Typeface))if(TextWidth(cell.Text,face.SizeInPoints)>cell.Width+.1)throw new Exception("Numeric text must not be clipped");
  }
  command["title"]="出击前";
  int lobbyRoster=0;
  foreach(object[] row in (IEnumerable)command["rows"]){
   row[1]="";row[0]=(lobbyRoster++%2)+1;
   var meta=(Dictionary<string,object>)row[4];meta.Remove("badge");meta["parts"]=new object[0];
   foreach(Dictionary<string,object> metric in (IEnumerable)meta["metrics"])metric["text"]=metric["key"].ToString()=="etwPing"?"38":"";
  }
  window.Render(command);
  var lobby=(Grid)((StackPanel)((Border)window.Content).Child).Children[1];
  foreach(UIElement item in lobby.Children){var cell=item as OverlayTextBlock;if(cell!=null&&cell.Typeface!=window.Text("38",18.25,1).Typeface)throw new Exception("Lobby Ping shrank");}
  var lobbyStripe=(Rectangle)lobby.Children[0];var neutral=(SolidColorBrush)Color("#748497");
  if(!(lobbyStripe.Fill is SolidColorBrush)||((SolidColorBrush)lobbyStripe.Fill).Color!=((SolidColorBrush)Color("#62b8ef")).Color)throw new Exception("Lobby proof color must show");
  if(lobbyStripe.Opacity!=.5)throw new Exception("Lobby color bar opacity test failed");
  foreach(object[] row in (IEnumerable)command["rows"])row[0]=0;
  window.Render(command);
  lobby=(Grid)((StackPanel)((Border)window.Content).Child).Children[1];
  lobbyStripe=(Rectangle)lobby.Children[0];
  if(!(lobbyStripe.Fill is SolidColorBrush)||((SolidColorBrush)lobbyStripe.Fill).Color!=neutral.Color)throw new Exception("Lobby without proof must stay neutral gray");
  if(lobbyStripe.Opacity!=.5)throw new Exception("Lobby neutral color bar opacity test failed");
  var recentRows=Json.DeserializeObject(@"[[1,""刀杀人书战技爵"","""",false,{""badge"":"""",""parts"":[{""text"":""Violet"",""action"":""steam"",""steamId"":""76561198000000001""}],""metrics"":[{""key"":""playtime"",""text"":""2870.8h"",""color"":""#ffffff"",""label"":""游戏时长""},{""key"":""etwPing"",""text"":""""},{""key"":""quality"",""text"":""""}]}],[3,""战技追"","""",false,{""badge"":"""",""parts"":[{""text"":""不如原神"",""action"":""steam"",""steamId"":""76561198000000002""},{""kind"":""note"",""text"":""哥们太卡了""}],""metrics"":[{""key"":""playtime"",""text"":""2085.1h"",""color"":""#ffffff"",""label"":""游戏时长""},{""key"":""etwPing"",""text"":""""},{""key"":""quality"",""text"":""""}]}]]");
  var recent=new OverlayHost();
  var recentData=new Dictionary<string,object>{{"title","最近一场"},{"visible",false},{"maxWidth",760},{"rows",recentRows},{"settings",new Dictionary<string,object>{{"overlayFontSize",20.0},{"overlayBackgroundOpacity",.35},{"overlayTextOpacity",1},{"overlayBarOpacity",.5},{"overlayOutline",false}}}};
  recent.Render(recentData);LayoutContent(recent);
  var recentSummary=CardSummary(recent,2);
  if(recentSummary==null||recentSummary.Children.Count!=2)throw new Exception("Screenshot regression: summary parts missing");
  var recentName=((Border)recentSummary.Children[0]).Child as OverlayTextBlock;var recentNote=recentSummary.Children[1] as OverlayTextBlock;
  if(recentName==null||recentName.Text!="不如原神"||!recentName.IsTextComplete())throw new Exception("Screenshot regression: nickname truncated");
  if(recentNote==null||recentNote.Text!="哥们太卡了"||!recentNote.IsTextComplete())throw new Exception("Screenshot regression: note lost its final character");
  if(!String.IsNullOrEmpty(dest))SavePng((FrameworkElement)recent.Content,recent.Width,((FrameworkElement)recent.Content).ActualHeight,System.IO.Path.Combine(System.IO.Path.GetDirectoryName(dest),System.IO.Path.GetFileNameWithoutExtension(dest)+"-recent.png"));
  recentData["maxWidth"]=190;recent.Render(recentData);LayoutContent(recent);
  var clippedSummary=CardSummary(recent,2);var clippedNote=clippedSummary==null?null:clippedSummary.Children[1] as OverlayTextBlock;
  if(clippedNote==null||clippedNote.IsTextComplete())throw new Exception("Width-limited annotation must still be trimmed");
  recent.Close();
  command["rows"]=Json.DeserializeObject(completeRows);command["title"]="进行中对局";
  var area=new Rect(-1920,30,1920,1050);
  if(LeftAt(area,760,-5)<area.Left||LeftAt(area,760,9999)+760>area.Right)throw new Exception("Extreme saved positions must be clamped");
  // Dragging must retain the left edge even before the parent saves preferences.
  bool handled=false;window.Left=window.workArea.Right-window.Width-25;
  window.WindowMessage(IntPtr.Zero,0x0231,IntPtr.Zero,IntPtr.Zero,ref handled);
  double draggedLeft=window.Left,draggingWidth=window.Width;command["rows"]=new object[0];command["maxWidth"]=760;window.Render(command);
  if(window.Width!=draggingWidth)throw new Exception("Content updates must wait until dragging ends");
  window.WindowMessage(IntPtr.Zero,0x0232,IntPtr.Zero,IntPtr.Zero,ref handled);
  if(Math.Abs(window.Left-draggedLeft)>.1)throw new Exception("Right-side drag moved left edge");
  command["rows"]=Json.DeserializeObject(completeRows);window.Render(command);
  if(Math.Abs(window.Left-draggedLeft)>.1||window.Left+window.Width>window.workArea.Right+.1)throw new Exception("Growth must respect dragged position and screen edge");
  window.Left=window.workArea.Left+30;window.WindowMessage(IntPtr.Zero,0x0231,IntPtr.Zero,IntPtr.Zero,ref handled);
  command["rows"]=Json.DeserializeObject(completeRows);window.Render(command);
  window.WindowMessage(IntPtr.Zero,0x0232,IntPtr.Zero,IntPtr.Zero,ref handled);
  if(Math.Abs(window.Left-(window.workArea.Left+30))>.1)throw new Exception("Left-side drag must pin the left edge");
  var legacy=new OverlayHost();var legacyData=new Dictionary<string,object>{{"title","旧位置"},{"visible",false},{"x",30},{"rows",Json.DeserializeObject(completeRows)},{"settings",new Dictionary<string,object>{{"overlayRightMargin",900}}}};
  legacy.Render(legacyData);
  if(Math.Abs(legacy.Left-(legacy.workArea.Left+30))>.1)throw new Exception("Old left-side positions must migrate to left anchoring");legacy.Close();
  window.Close();Console.WriteLine("PASS");return 0;
 }
 [STAThread] public static int Main(string[] args) {
  Console.InputEncoding=new UTF8Encoding(false);Console.OutputEncoding=new UTF8Encoding(false);
  if(args.Length>0&&args[0]=="--self-test"){try{return SelfTest(args.Length>1?args[1]:null);}catch(Exception e){Console.Error.WriteLine(e.Message);return 1;}}
  var app=new Application();var window=new OverlayHost();app.MainWindow=window;window.Closed+=delegate {Console.Error.WriteLine("window-closed");};
  int parent=0;if(args.Length==2&&args[0]=="--parent-pid")Int32.TryParse(args[1],out parent);
  Console.Error.WriteLine("start parent="+parent.ToString()+" pid="+Process.GetCurrentProcess().Id.ToString());
  var reader=new Thread(delegate() {
   try {string line;while((line=Console.ReadLine())!=null) {var parsed=new JavaScriptSerializer().DeserializeObject(line) as Dictionary<string,object>;if(parsed==null)continue;var command=parsed;app.Dispatcher.BeginInvoke(new Action(delegate {try{window.Command(command);}catch(Exception e){Emit(new {type="error",error=e.Message});}}));}}
   finally {Console.Error.WriteLine("stdin-eof");app.Dispatcher.BeginInvoke(new Action(delegate {app.Shutdown();}));}
  });reader.IsBackground=true;reader.Start();app.Run();return 0;
 }
}
}
